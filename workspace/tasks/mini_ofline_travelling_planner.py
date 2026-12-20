import asyncio
from functools import partial
from typing import TypedDict, Annotated, Literal

from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.constants import START, END
from langgraph.graph import add_messages, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator

MODEL = "google_genai:gemini-3.5-flash-lite"
CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]


class ModelState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    tasks: list[CostTask]


class MessageClassifier(BaseModel):
    tasks: list[CostTask] = Field(
        default_factory=list,
        description=(
            "One or more cost calculations requested by the user. "
            "Use empty list only if no cost calculation is needed."
        ),
    )
    reason: str = Field(..., max_length=300)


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



TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]



def build_graph(llm, checkpointer=None):
    llm_with_tools = llm.bind_tools(TOOLS)

    async def build_agent(state: ModelState) -> dict:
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
                "Always call the available tools (calc_stay_cost, calc_transport_cost, calc_daily_food) "
                "for all cost calculations instead of calculating in your head. "
                "When parameters change in follow-up messages, reuse unchanged values from the conversation "
                "history and recalculate affected parts with tools. "
                "If a tool returns an error, explain it clearly and ask for corrected inputs. "
                "At the end, show a short breakdown per category and the total cost."
            ),
        }
        response_from_ai: AIMessage = await llm_with_tools.ainvoke(
            [system, *state["messages"]]
        )
        return {"messages": [response_from_ai]}

    graph = StateGraph(ModelState)
    graph.add_node("classifier", partial(classify_msg, llm=llm))
    graph.add_node("agent", build_agent)
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))

    graph.add_edge(START, "classifier")
    graph.add_edge("classifier", "agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")

    # checkpointer — хранилище снапшотов по (thread_id, checkpoint_id); держит память треда, историю и ветки.
    # MemorySaver() — дефолтный fallback в RAM (пропадёт после выхода из процесса; в проде — Postgres/SQLite).
    return graph.compile(checkpointer=checkpointer or MemorySaver())



async def output1(graph, config):
    out1 = await graph.ainvoke(
        {
            "messages": [
                HumanMessage(
                    content="ARPU 120, gross margin 0.7, CAC 840. Какая окупаемость в месяцах?"
                )
            ]
        },
        config=config,
    )
    print("Ответ 1:", extract_text(out1["messages"][-1].content))

async def output2(graph, config):
    out2 = await graph.ainvoke(
        {
            "messages": [
                HumanMessage(
                    content="А если CAC вырастет до 1260?")
            ]
        },
        config=config,
    )
    print("Ответ 2:", extract_text(out2["messages"][-1].content))


async def main():
    api_key = key_validator.check_key()
    llm = init_chat_model(MODEL, api_key=api_key)
    graph = build_graph(llm, checkpointer=MemorySaver())
    config = {   # config (с thread_id) — это как «ключ» к конкретному диалогу/истории
        "configurable": {
            "thread_id": "biz-thread-1"
        },
        "recursion_limit": 25,
    }

    await output1(graph, config)
    await output2(graph, config)
    while True:
        user_input = input("Enter your message (or 'exit'): ").strip()
        if not user_input:
            continue
        if user_input.lower() == "exit":
            print("GoodBye")
            break

        specs = await graph.ainvoke(
            {"messages": [HumanMessage(content=user_input)]},
            config=config,
        )
        print(extract_text(specs["messages"][-1].content))


    ## snapshot (StateSnapshot) — слепок состояния в конкретной точке: values (ModelState), next, config, метаданные.
    snapshot = await graph.aget_state(config)
    print("Сообщений в треде:", len(snapshot.values.get("messages", [])))
    print("Следующий узел:", snapshot.next)

    history = []
    async for each_snapshot in graph.aget_state_history(config):
        history.append(each_snapshot)

    if len(history) > 2:
        older = history[2]
        for each_snapshot in history:
            if not each_snapshot.next:
                older = each_snapshot
                break

        fork_config = await graph.aupdate_state(
            older.config,
            {"messages": [HumanMessage(content="Пересчитай при марже 0.5 и CAC 840")]},
        )
        branched = await graph.ainvoke(None, config=fork_config)
        print("Ветка от прошлого шага:", extract_text(branched["messages"][-1].content))


if __name__ == "__main__":
    asyncio.run(main())

