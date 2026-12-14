import asyncio
from typing import Annotated
from typing_extensions import TypedDict

from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.graph.message import add_messages
from langchain.chat_models import init_chat_model

from workspace import key_validator
from workspace.answer_validator import extract_text

MODEL = "google_genai:gemini-3.5-flash-lite"

obtained_key = key_validator.check_key()
llm = init_chat_model(
    MODEL,
    api_key=obtained_key,
)


class State(TypedDict):
    messages: Annotated[list, add_messages]


async def chat_bot(state: State):
    response = await llm.ainvoke(state["messages"])
    return {"messages": [response]}


graph_builder = StateGraph(State)
graph_builder.add_node("chat_bot", chat_bot)
graph_builder.add_edge(START, "chat_bot")
graph_builder.add_edge("chat_bot", END)

graph = graph_builder.compile()


async def main() -> None:
    user_input = input("Enter your message: ")
    state = await graph.ainvoke(
        {"messages": [{"role": "user", "content": user_input}]}
    )
    print(extract_text(state["messages"][-1].content))

if __name__ == "__main__":
    asyncio.run(main())