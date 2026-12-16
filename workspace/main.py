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
async def classify_message(state: State):
    last_msg = state["messages"][-1].content
    classifier_llm = llm.with_structured_output(MessageClassifier)
    result = classifier_llm.invoke([{
            "role": "system",
            "content": """Classify the user message as either:
            - 'emotional': if it asks for emotional support, therapy, deals with feelings, or personal problems
            - 'logical': if it asks for facts, information, logical analysis, or practical solutions
            """
        },
        {
            "role": "user",
            "content": last_msg,
        }
    ])
    return {
        "messages_type": result.message_type
    }

def router(state: State):
    msg_type = state.get("message_type", "logical")
    if msg_type == "emotional":
        return {
            "next": "therapist"
        }
    else:
        return {
            "next":"logical"
        }



async def therapist_agent(state: State):
    last_msg = state["messages"][-1].content
    messages = [
        {"role": "system",
         "content": """You are a compassionate therapist. Focus on the emotional aspects of the user's message.
                            Show empathy, validate their feelings, and help them process their emotions.
                            Ask thoughtful questions to help them explore their feelings more deeply.
                            Avoid giving logical solutions unless explicitly asked."""
         },
        {"role": "user",
         "content": last_msg }
    ]
    reply = llm.invoke(messages)
    return {
        "messages": [{
            "role": "system",
            "content": reply.content
        }]
    }


async def logical_agent(state: State):
    last_message = state["messages"][-1]

    messages = [
        {"role": "system",
         "content": """You are a purely logical assistant. Focus only on facts and information.
            Provide clear, concise answers based on logic and evidence.
            Do not address emotions or provide emotional support.
            Be direct and straightforward in your responses."""
         },
        {
            "role": "user",
            "content": last_message.content
        }
    ]
    reply = llm.invoke(messages)
    return {"messages": [{"role": "assistant", "content": reply.content}]}

def define_agent(state: State) -> str:
    current_type = state.get("next")
    if current_type == "logical":
        return "logical"
    return "therapist"


# Создаём конструктор графа с нашей схемой состояния State
graph_builder = StateGraph(State)
graph_builder.add_node("classifier", classify_message)
graph_builder.add_node("router", router)
graph_builder.add_node("therapist", therapist_agent)
graph_builder.add_node("logical", logical_agent)


graph_builder.add_edge(START, "classifier")
graph_builder.add_edge("classifier", "router")
graph_builder.add_conditional_edges(
    "router",
    define_agent,
    {
        "therapist" : "therapist",
        "logical" : "logical"
     })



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