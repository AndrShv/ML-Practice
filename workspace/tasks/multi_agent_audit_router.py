import asyncio
from functools import partial
from pathlib import Path
from typing import TypedDict, Annotated, Literal
import numpy as np
import pandas as pd
from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage
from workspace.answer_validator import extract_text
from workspace.scripts import key_validator
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.constants import START, END
from langgraph.graph import add_messages, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CSV_DIR = BASE_DIR / "csv"
data = pd.read_csv(CSV_DIR / "trips_250.csv")

with_out_duplicates = data.drop_duplicates(subset=["trip_id"], keep="first")

dropped_columns = ["nights", "hotel_per_night", "ticket_per_person", "food_per_day"]
sorted_trips = with_out_duplicates.dropna(subset=dropped_columns)
validated_trips = sorted_trips[
    (sorted_trips["nights"] > 0) &
    (sorted_trips["people"] > 0) &
    (sorted_trips["hotel_per_night"] >= 0) &
    (sorted_trips["ticket_per_person"] >= 0) &
    (sorted_trips["food_per_day"] >= 0)
    ]

RATES = {
    "USD": 1.0,
    "EUR": 1.1,
}

validated_trips["currency"] = validated_trips["currency"].replace(
    {
        "USD": "EUR",
        "N/A": None
    }
)

validated_trips["rate"] = validated_trips["currency"].map(RATES)
transferable_columns = ["hotel_per_night", "ticket_per_person", "food_per_day"]
# .mul(...) — это метод умножения в pandas (аналог знака *, но с возможностью указать направление).
validated_trips[transferable_columns] = validated_trips[transferable_columns].mul(validated_trips["rate"], axis=0)

# print(validated_trips[transferable_columns + ["currency"]].head())


validated_trips["rate"] = validated_trips["currency"].map(RATES)
validated_trips["stay_cost_usd"] = (
        validated_trips["nights"] * validated_trips["hotel_per_night"] * validated_trips["rate"]
)
validated_trips["transport_cost_usd"] = (
        validated_trips["people"] * validated_trips["ticket_per_person"] * validated_trips["rate"]
)

validated_trips["food_cost_usd"] = (
        validated_trips["people"]
        * validated_trips["food_per_day"]
        * (validated_trips["nights"] + 1)
        * validated_trips["rate"]
)

validated_trips["total_cost_usd"] = (
        validated_trips["stay_cost_usd"]
        + validated_trips["transport_cost_usd"]
        + validated_trips["food_cost_usd"]
)

grouped_data = (validated_trips.groupby(by="city")["total_cost_usd"]
                .agg(trips="count",
                     mean="mean",
                     median="median",
                     std="std",
                     p90=lambda s: np.percentile(s.to_numpy(), 90),
                     )
                .round(2)
                .sort_values(by="mean", ascending=False)
                )
# print(grouped_data.head())

MODEL = "google_genai:gemini-3.5-flash-lite"
CostTasks = Literal["stay_cost", "daily_food_cost", "transport_cost"]
status_for_audits = Literal["ok", "quarantine"]


@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Calculate the hotel cost for the given number of nights and price per night."""
    if nights <= 0 or price_per_night < 0:
        raise ValueError("nights must be positive and price_per_night non-negative")
    return round(nights * price_per_night, 2)


@tool
async def calc_transport_cost(people: int, ticket_price_per_person: float, extra_fees: float = 0.0) -> float:
    """Calculate transport cost from passenger count, ticket price, and optional extra fees."""
    if people <= 0 or ticket_price_per_person < 0 or extra_fees < 0:
        raise ValueError("Invalid transport parameters")
    return round(people * ticket_price_per_person + extra_fees, 2)


@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> float:
    """Calculate total food cost for all people across days (+1 buffer day for check-in/out meals)."""
    if people <= 0 or days <= 0 or daily_per_person < 0:
        raise ValueError("Invalid food parameters")
    return round(people * daily_per_person * (days + 1), 2)


async def classify_msg(state: ModelState, llm):
    last_msg = state["messages"][-1].content
    classifier_llm = llm.with_structured_output(MessageClassifier)
    result: MessageClassifier = await classifier_llm.ainvoke(
        [
            {
                "role": "system",
                "content": (
                    "Select all relevant cost tasks from the message:\n"
                    "- stay_cost: hotel, nights, rooms\n"
                    "- daily_food_cost: meals, food per day\n"
                    "- transport_cost: flights, tickets, transfers, fees\n"
                    "If the user modifies previous trip parameters (e.g. 'now 3 people'), "
                    "keep affected tasks or include all relevant ones."
                ),
            },
            {
                "role": "user",
                "content": last_msg
            },
        ]
    )
    tasks = list(dict.fromkeys(result.tasks))
    return {"tasks": tasks}


class ModelState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    tasks: list[CostTasks]
    trip_id: str
    audit_status: list[status_for_audits]


class MessageClassifier(BaseModel):
    tasks: list[CostTasks] = Field(
        default_factory=list,
        description=(
            "One or more cost calculations requested by the user. "
            "Useа empty list only if no cost calculation is needed."
        ),
    )
    reason: str = Field(..., max_length=300)


ALL_TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]


async def run_thread(graph, thread_id: str, request_prompt: str) -> tuple[str, str]:
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 20,
    }
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content=request_prompt)]
        },
        config=config,
    )
    return thread_id, extract_text(result["messages"][-1].content)


def build_graph(llm, agent_prompt: str, checkpointer):
    llm_with_tools = llm.bind_tools(ALL_TOOLS)

    async def build_agent(state: ModelState):
        tasks = state.get("tasks") or []
        tasks_hint = (
            f"Detected requested cost categories for this turn: {', '.join(tasks)}. "
            if tasks
            else "No specific cost category detected; inspect history or answer directly. "
        )
        system = {
            "role": "system",
            "content": (
                "You are a pragmatic trip budget planner. "
                f"{tasks_hint}"
                f"{agent_prompt}"
                "Always call the available tools (calc_stay_cost, calc_transport_cost, calc_daily_food) "
                "for all cost calculations instead of calculating in your head. "
                "When parameters change in follow-up messages, reuse unchanged values from the conversation "
                "history and recalculate affected parts with tools. "
                "If a tool returns an error, explain it clearly and ask for corrected inputs. "
                "At the end, show a short breakdown per category and the total cost."
            ),
        }
        response_from_ai: AIMessage = await llm_with_tools.ainvoke(
            [system, *state["messages"]],
        )
        return {
            "messages": [response_from_ai]
        }

    graph = StateGraph(ModelState)
    graph.add_node("classifier", partial(classify_msg, llm=llm))
    graph.add_node("agent", partial(build_agent))
    graph.add_node("tools", ToolNode(ALL_TOOLS, handle_tool_errors=True))

    graph.add_edge(START, "classifier")
    graph.add_edge("classifier", "agent")
    graph.add_conditional_edges("agent", tools_condition, {
        "tools": "tools",
        END: END
    })
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer or MemorySaver())


async def main():
    api_key = key_validator.check_key()
    llm = init_chat_model(MODEL, api_key=api_key, timeout=30, max_retries=2)
    shared_memory = MemorySaver()

    forensic_auditor_graph = build_graph(
        llm,
        "You are a forensic travel auditor. Always call tools, flag anomalies (zero/negative values, missing fields, duplicate trip_ids, extreme p90 outliers), and list exact discrepancies vs baseline math.",
        shared_memory,
    )
    fx_hedge_graph = build_graph(
        llm,
        "You are an FX and sensitivity analyst. Always call tools, compare EUR vs USD exposure, and report how a +10% FX shift or +$15/day food inflation changes the total.",
        shared_memory,
    )
    group_optimizer_graph = build_graph(
        llm,
        "You are a group-trip cost optimizer. Always call tools, break down per-person cost, and highlight where adding/removing 1 traveler or 1 night shifts unit economics most.",
        shared_memory,
    )
    ALL_GRAPHS = {
        "forensic": forensic_auditor_graph,
        "fx": fx_hedge_graph,
        "group": group_optimizer_graph,
    }
    DEFAULT_THREADS = {
        "forensic": "forensic:TRIP-0026",
        "fx": "fx:TRIP-0003",
        "group": "group:TRIP-0002",
    }
    active_agent = "group"
    active_thread_id = "group:TRIP-0002"

    jobs = [
        run_thread(
            forensic_auditor_graph,
            "forensic:TRIP-0026",
            "Audit TRIP-0026 (Lisbon, 0.0 nights, 2 people, hotel 122.93, ticket 308.77, food 62.16, USD). "
            "Flag invalid parameters and explain what needs fixing.",
        ),
        run_thread(
            fx_hedge_graph,
            "fx:TRIP-0003",
            "Audit TRIP-0003 (Lisbon, 2 nights, 5 people, hotel 153.53, ticket 128.35, food 48.72, EUR, rate 1.1). "
            "Calculate costs and show EUR/USD impact.",
        ),
        run_thread(
            group_optimizer_graph,
            "group:TRIP-0002",
            "Optimize TRIP-0002 (Vienna, 5 nights, 4 people, hotel 265.63, ticket 532.4, food 55.52, USD). "
            "Calculate costs and per-person breakdown.",
        ),
    ]

    results = await asyncio.gather(*jobs)
    for thread_id, answer in results:
        print(f"\n=== {thread_id} ===\n{answer}")

    while True:
        user_input = (await asyncio.to_thread(input,
                                              f"\n[{active_thread_id}] Enter message ('exit', 'agent <name>', 'thread <id>'): ")).strip()
        if not user_input:
            continue
        if user_input.lower() == "exit":
            print("GoodBye")
            break
        if user_input.lower().startswith("agent "):
            name = user_input.split(maxsplit=1)[1].strip()
            if name in ALL_GRAPHS:
                active_agent = name
                active_thread_id = DEFAULT_THREADS[name]
                print(f"Switched to agent={active_agent}, thread={active_thread_id}")
            else:
                print(f"Unknown agent. Available: {', '.join(ALL_GRAPHS)}")
            continue
        if user_input.lower().startswith("thread "):
            active_thread_id = user_input.split(maxsplit=1)[1].strip()
            print(f"Switched thread_id to {active_thread_id}")
            continue

        thread_id, reply = await run_thread(ALL_GRAPHS[active_agent], active_thread_id, user_input)
        print(f"\n=== {thread_id} ===\n{reply}")


if __name__ == "__main__":
    asyncio.run(main())
