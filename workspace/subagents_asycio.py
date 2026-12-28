import asyncio
from functools import partial
from typing import Annotated, Literal, TypedDict

from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.constants import END, START
from langgraph.graph import StateGraph, add_messages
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
    tasks: list[CostTask] = Field(default_factory=list)
    reason: str = Field(..., max_length=300)


@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Hotel cost for nights * price_per_night."""
    return round(nights * price_per_night, 2)


@tool
async def calc_transport_cost(people: int, ticket_price_per_person: float, extra_fees: float = 0.0) -> float:
    """Transport cost for passengers + optional fees."""
    return round(people * ticket_price_per_person + extra_fees, 2)


@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> float:
    """Food cost for people * daily_per_person * (days + 1)."""
    return round(people * daily_per_person * (days + 1), 2)


TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]


def build_planner_graph(llm, role_prompt: str, checkpointer):
    llm_with_tools = llm.bind_tools(TOOLS)

    async def classifier_node(state: ModelState) -> dict:
        last_msg = extract_text(state["messages"][-1].content)
        structured_llm = llm.with_structured_output(MessageClassifier)
        res: MessageClassifier = await structured_llm.ainvoke(
            [
                {
                    "role": "system",
                    "content": "Pick relevant cost tasks: stay_cost, daily_food_cost, transport_cost."
                },
                {
                    "role": "user",
                    "content": last_msg
                },
            ]
        )
        return {
            "tasks": list(dict.fromkeys(res.tasks))
        }

    async def agent_node(state: ModelState) -> dict:
        system = {
            "role": "system",
            "content": role_prompt
        }
        ai_msg: AIMessage = await llm_with_tools.ainvoke([system, *state["messages"]])
        return {"messages": [ai_msg]}

    graph = StateGraph(ModelState)
    graph.add_node("classifier", partial(classifier_node))
    graph.add_node("agent", partial(agent_node))
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))

    graph.add_edge(START, "classifier")
    graph.add_edge("classifier", "agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer)


async def run_thread(graph, thread_id: str, prompt: str) -> tuple[str, str]:
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 20
    }
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content=prompt)]
        },
        config=config,
    )
    return thread_id, extract_text(result["messages"][-1].content)


async def main() -> None:
    api_key = key_validator.check_key()
    llm = init_chat_model(MODEL, api_key=api_key, timeout=30, max_retries=2)

    # Общий checkpointer допустим, пока ключи thread_id строго разные
    shared_saver = MemorySaver()

    # Разные "агенты" (разные системные роли / графы)
    budget_graph = build_planner_graph(
        llm,
        "You are a strict trip budget planner. Always call tools and give a concise total.",
        shared_saver,
    )
    luxury_graph = build_planner_graph(
        llm,
        "You are a comfort-first travel planner. Always call tools, add a short note on comfort extras.",
        shared_saver,
    )

    jobs = [
        run_thread(budget_graph, "budget-paris", "2 чел, 4 ночи, отель $90, перелёт $250, еда $35/день"),
        run_thread(budget_graph, "budget-rome", "2 чел, 3 ночи, отель $80, перелёт $200, еда $40/день"),
        run_thread(luxury_graph, "luxury-paris", "2 чел, 4 ночи, отель $240, перелёт $450, еда $90/день"),
    ]

    results = await asyncio.gather(*jobs)
    for thread_id, answer in results:
        print(f"\n=== {thread_id} ===\n{answer}")


if __name__ == "__main__":
    asyncio.run(main())