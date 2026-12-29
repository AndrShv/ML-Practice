import asyncio
from functools import partial
from typing import Annotated, Literal, TypedDict, get_args

import dspy
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.constants import END, START
from langgraph.graph import StateGraph, add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator

MODEL = "google_genai:gemini-3.5-flash-lite"
DSPY_MODEL = "gemini/gemini-3.5-flash-lite"

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]
ALLOWED_TASKS = set(get_args(CostTask))


class ModelState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    tasks: list[CostTask]


# 1. DSPy-сигнатура: контракт "вход -> выход"
class TaskClassifierSig(dspy.Signature):
    """Выбирает, какие категории расходов нужно посчитать."""
    last_message: str = dspy.InputField(desc="Запрос пользователя")
    tasks: list[CostTask] = dspy.OutputField(
        desc="Только значения из: stay_cost, daily_food_cost, transport_cost"
    )
    reason: str = dspy.OutputField(desc="Краткая причина выбора")


@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Hotel cost for nights * price_per_night."""
    return round(nights * price_per_night, 2)


@tool
async def calc_transport_cost(
        people: int, ticket_price_per_person: float, extra_fees: float = 0.0
) -> float:
    """Transport cost for passengers + optional fees."""
    return round(people * ticket_price_per_person + extra_fees, 2)


@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> float:
    """Food cost for people * daily_per_person * (days + 1)."""
    return round(people * daily_per_person * (days + 1), 2)


TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]


def build_graph(llm, classifier, role_prompt: str):
    llm_with_tools = llm.bind_tools(TOOLS)

    # 2. Узел классификации: вызывает DSPy вместо with_structured_output
    async def classifier_node(state: ModelState) -> dict:
        last_msg = extract_text(state["messages"][-1].content)
        pred = await asyncio.to_thread(classifier, last_message=last_msg)

        # Фильтруем только допустимые значения и убираем дубликаты
        raw_tasks = getattr(pred, "tasks")
        if isinstance(raw_tasks, str):
            raw_tasks = [t.strip() for t in raw_tasks.split(",") if t.strip()]

        if raw_tasks is None or raw_tasks == []:
            raw_tasks = []
        tasks = []
        for t in dict.fromkeys(raw_tasks):
            if t in ALLOWED_TASKS:
                tasks.append(t)

        return {"tasks": tasks}

    async def agent_node(state: ModelState) -> dict:
        tasks_hint = ", ".join(state["tasks"]) if state["tasks"] else "all needed"
        system = {
            "role": "system",
            "content": f"{role_prompt}\nFocus on these tasks: {tasks_hint}."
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
    return graph.compile(checkpointer=MemorySaver())


async def run_thread(graph, thread_id: str, prompt: str):
    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content=prompt)],
        },
        config=config,
    )
    return thread_id, extract_text(result["messages"][-1].content)

async def main() -> None:
    api_key = key_validator.check_key()

    dspy.configure(lm=dspy.LM(DSPY_MODEL, api_key=api_key))
    classifier = dspy.Predict(TaskClassifierSig)

    llm = init_chat_model(model=MODEL,
                          api_key=api_key,
                          timeout=30,
                          max_retries=2
                          )
    luxury_agent = (
        build_graph(llm,
                    classifier,
                    "You are a comfort-first travel planner. "
                    "Always call tools, add a short note on comfort extras."
                    )
    )
    budget_agent = (
        build_graph(
            llm,
            classifier,
            "You are a strict trip budget planner. Always call tools and give a concise total.",
        )
    )

    jobs = [
        run_thread(luxury_agent, "budget-paris", "2 чел, 4 ночи, отель $90, перелёт $250, еда $35/день"),
        run_thread(budget_agent, "budget-paris", "2 чел, 4 ночи, отель $90, перелёт $250, еда $35/день"),
        run_thread(budget_agent, "budget-rome", "2 чел, 3 ночи, отель $80, перелёт $200, еда $40/день"),

    ]
    result = await asyncio.gather(*jobs)
    for thread_id, answer in result:
        print(f"\n=== {thread_id} ===\n{answer}")


if __name__ == "__main__":
    asyncio.run(main())