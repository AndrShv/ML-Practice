import asyncio
from functools import partial

from langchain.chat_models import init_chat_model
from langgraph.constants import END, START
from langgraph.graph import StateGraph
from workspace.scripts import key_validator
from workspace.agents.business_agent import business_agent
from workspace.answer_validator import extract_text
from workspace.agents.logical_agent import logical_agent
from workspace.agents.therapist_agent import therapist_agent
from workspace.dto.agent_dto import AgentState, MessageClassifier, BusinessAdvice

MODEL = "google_genai:gemini-3.5-flash-lite"

obtained_key = key_validator.check_key()
llm = init_chat_model(
    MODEL,
    api_key=obtained_key,
)


async def classify_message(specs: AgentState):
    last_msg = specs["messages"][-1].content
    classifier_llm = llm.with_structured_output(MessageClassifier)
    result = await classifier_llm.ainvoke(
        [
            {
                "role": "system",
                "content": """Classify the user message as either:
            - 'emotional': if it asks for emotional support, therapy, deals with feelings, or personal problems
            - 'logical': if it asks for facts, information, logical analysis, or practical solutions
            - 'business': if it asks about building, validating, monetizing, marketing, managing, or scaling a business or startup
            """,
            },
            {
                "role": "user",
                "content": last_msg,
            },
        ]
    )
    return {"message_type": result.message_type}


async def router(specs: AgentState):
    msg_type = specs.get("message_type") or "logical"
    if msg_type == "emotional":
        return {"next": "therapist"}
    elif msg_type == "business":
        return {"next": "business"}
    return {"next": "logical"}


def define_agent(specs: AgentState) -> str:
    current_type = specs.get("next")
    if current_type == "logical":
        return "logical"
    elif current_type == "business":
        return "business"
    return "therapist"


graph_builder = StateGraph(AgentState)
graph_builder.add_node("classifier", partial(classify_message))
graph_builder.add_node("router", partial(router))
graph_builder.add_node("therapist", partial(therapist_agent, llm=llm))
graph_builder.add_node("logical", partial(logical_agent, llm=llm))
graph_builder.add_node("business", partial(business_agent, advice=BusinessAdvice, llm=llm))

graph_builder.add_edge(START, "classifier")
graph_builder.add_edge("classifier", "router")
graph_builder.add_conditional_edges(
    "router",
    define_agent,
    {
        "therapist": "therapist",
        "logical": "logical",
        "business": "business"
    },
)
graph_builder.add_edge("therapist", END)
graph_builder.add_edge("logical", END)
graph_builder.add_edge("business", END)

graph = graph_builder.compile()


async def main() -> None:
    while True:
        user_input = input("Enter your message (or 'exit'): ").strip()
        if user_input.lower() == "exit":
            print("GoodBye")
            break

        specs = await graph.ainvoke(
            {"messages": [{"role": "user", "content": user_input}]}
        )
        print(extract_text(specs["messages"][-1].content))


if __name__ == "__main__":
    asyncio.run(main())
