import asyncio
from functools import partial
from typing import TypedDict, Annotated

from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.constants import START
from langgraph.graph import add_messages, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator

MODEL = "google_genai:gemini-3.5-flash-lite"



class ReActState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]



@tool
async def calc_cac_payback_months(arpu_monthly: float, gross_margin: float, cac: float) -> float:
    """Calculate CAC payback period in months based on ARPU, gross margin, and CAC."""
    monthly_contribution = arpu_monthly * gross_margin
    if monthly_contribution <= 0:
        raise ValueError("monthly_contribution must be positive")
    return round(cac / monthly_contribution, 2)

TOOLS = [calc_cac_payback_months]

def build_react_graph(llm, checkpointer=None):
    llm_with_tools = llm.bind_tools(TOOLS)

    async def agent_node(state: ReActState):
        system = {
            "role": "system",
            "content": (
                "You are a pragmatic business advisor. "
                "Use tools for exact unit-economics calculations before concluding."
            ),
        }
        response: AIMessage = await llm_with_tools.ainvoke([system, *state["messages"]])
        return {"messages": [response]}

    builder = StateGraph(ReActState)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))

    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")

    return builder.compile(checkpointer=checkpointer or MemorySaver())

async def main() -> None:
    api_key = key_validator.check_key()
    llm = init_chat_model(MODEL, api_key=api_key)
    graph = build_react_graph(llm, checkpointer=MemorySaver())

    config = {
        "configurable": {"thread_id": "biz-thread-1"},
        "recursion_limit": 25,
    }

    # Ход 1: вызов инструмента и возврат в agent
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

    # Ход 2: продолжение того же thread_id с сохранением истории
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

    # Аудит текущего снимка состояния
    snapshot = await graph.aget_state(config)
    print("Сообщений в треде:", len(snapshot.values["messages"]))
    print("Следующий узел:", snapshot.next)

    # История чекпоинтов и ветвление от более раннего шага (time-travel)
    history = [s async for s in graph.aget_state_history(config)]
    if len(history) > 2:
        older = history[2]
        fork_config = await graph.aupdate_state(
            older.config,
            {"messages": [HumanMessage(content="Пересчитай при марже 0.5 и CAC 840")]},
        )
        branched = await graph.ainvoke(None, config=fork_config)
        print("Ветка от прошлого шага:", extract_text(branched["messages"][-1].content))


if __name__ == "__main__":
    asyncio.run(main())