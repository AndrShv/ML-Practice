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
print(grouped_data.head())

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


TASK_TO_TOOLS: dict[CostTasks, list] = {
    "stay_cost": [calc_stay_cost],
    "transport_cost": [calc_transport_cost],
    "daily_food_cost": [calc_daily_food],
}


async def run_thread(graph, thread_id: str, prompt: str) -> tuple[str, str]:
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 20,
    }
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content=prompt)]
        },
        config=config,
    )
    return thread_id, extract_text(result["messages"][-1].content)


def build_graph(llm, prompt: str, checkpointer):
    llm_with_tools = llm.bind_tools(TASK_TO_TOOLS)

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
                f"{prompt}"
                "Always call the available tools (calc_stay_cost, calc_transport_cost, calc_daily_food) "
                "for all cost calculations instead of calculating in your head. "
                "When parameters change in follow-up messages, reuse unchanged values from the conversation "
                "history and recalculate affected parts with tools. "
                "If a tool returns an error, explain it clearly and ask for corrected inputs. "
                "At the end, show a short breakdown per category and the total cost."
            ),
        }
        response_from_ai: AIMessage = llm_with_tools.ainvoke(
            [system, *state["messages"]],
        )
        return {
            "messages": [response_from_ai]
        }

    graph = StateGraph(ModelState)
    graph.add_node("classifier", partial(classify_msg, llm=llm))
    graph.add_node("agent", partial(build_agent))
    graph.add_node("tools", ToolNode(TASK_TO_TOOLS, handle_tool_errors=True))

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

    budget_graph = build_graph(
        llm,
        "You are a strict trip budget planner. Always call tools and give a concise total.",
        shared_memory,
    )
    luxury_graph = build_graph(
        llm,
        "You are a comfort-first travel planner. Always call tools, add a short note on comfort extras.",
        shared_memory,
    )
