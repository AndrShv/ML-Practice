import asyncio
from typing import Annotated, Literal

from pydantic import BaseModel, Field
from typing_extensions import TypedDict

from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.graph.message import add_messages
from langchain.chat_models import init_chat_model

from workspace import key_validator
from workspace.answer_validator import extract_text

MODEL = "google_genai:gemini-3.5-flash-lite"
# Получаем API-ключ и создаём объект модели (клиент LLM), с которым будем работать дальше
obtained_key = key_validator.check_key()
llm = init_chat_model(
    MODEL,
    api_key=obtained_key,
)
class MessageClassifier(BaseModel):
    message_type: Literal["emotional", "logical"] = Field(
        ...,
        description="Classify if the message requires an emotional(therapist) or logical response")



# Описываем схему общего состояния графа (аналог DTO/контейнера данных между шагами):
# messages — список сообщений, а add_messages говорит LangGraph добавлять/обновлять
# сообщения в этом списке, а не перезаписывать его целиком при каждом возврате из узла
class State(TypedDict):
    messages: Annotated[list, add_messages]
    message_type: str | None



# Узел (node) графа: получает текущее состояние, асинхронно отправляет сообщения в модель
# и возвращает словарь только с новым сообщением, которое add_messages допишет в state["messages"]
async def chat_bot(state: State):
    response = await llm.ainvoke(state["messages"])
    return {"messages": [response]}


# Создаём конструктор графа с нашей схемой состояния State
graph_builder = StateGraph(State)
# Регистрируем узел с именем "chat_bot" и привязываем к нему функцию chat_bot
graph_builder.add_node("chat_bot", chat_bot)
# Задаём вход в граф: при старте сразу переходим в узел "chat_bot"
graph_builder.add_edge(START, "chat_bot")
# Задаём выход из графа: после узла "chat_bot" завершаем выполнение
graph_builder.add_edge("chat_bot", END)

# Компилируем граф: проверяем связи и получаем готовый к запуску объект графа
graph = graph_builder.compile()


async def main() -> None:
    user_input = input("Enter your message: ")
    state = await graph.ainvoke(
        {"messages": [{"role": "user", "content": user_input}]}
    )
    print(extract_text(state["messages"]))
    print(extract_text(state["messages"][-1].content))

if __name__ == "__main__":
    asyncio.run(main())