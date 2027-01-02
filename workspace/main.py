import asyncio
from functools import partial

from langchain.chat_models import init_chat_model
from langgraph.constants import END, START
from langgraph.graph import StateGraph
from workspace.scripts import key_validator
from workspace.answer_validator import extract_text


from typing import TypedDict, Annotated, Literal, Any

from langgraph.graph import add_messages
from pydantic import BaseModel, Field


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    message_type: str | None
    next: str | None

class MessageClassifier(BaseModel):
    message_type: Literal["emotional", "logical", "business"] = Field(
        ...,
        description=(
            "Classify if the message requires an emotional (therapist), "
            "logical or business response"
        ),
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence in choosing the message category (0.0 to 1.0)",
    )
    reason: str = Field(
        ...,
        min_length=1,
        max_length=1024,
        description="A short explanation (1 sentence) why this category is chosen",
    )


class BusinessAdvice(BaseModel):
    action_steps: list[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description=("The certained steps in near future")
    )

    key_risks_in_actions: list[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description=("The major risks, where attention is mostly required")
    )


MODEL = "google_genai:gemini-3.5-flash-lite"

obtained_key = key_validator.check_key()
llm = init_chat_model(
    MODEL,
    api_key=obtained_key,
)

async def logical_agent(specs: AgentState, llm: Any):
    last_message = specs["messages"][-1]
    messages = [
        {
            "role": "system",
            "content": """You are a purely logical assistant. Focus only on facts and information.
Provide clear, concise answers based on logic and evidence.
Do not address emotions or provide emotional support.
Be direct and straightforward in your responses.""",
        },
        {
            "role": "user",
            "content": last_message.content
        },
    ]
    reply = await llm.ainvoke(messages)
    return {"messages": [{"role": "assistant", "content": reply.content}]}

async def therapist_agent(specs: AgentState, llm: Any):
    last_msg = specs["messages"][-1].content
    messages = [
        {
            "role": "system",
            "content": """You are a compassionate therapist. Focus on the emotional aspects of the user's message.
Show empathy, validate their feelings, and help them process their emotions.
Ask thoughtful questions to help them explore their feelings more deeply.
Avoid giving logical solutions unless explicitly asked.""",
        },
        {"role": "user", "content": last_msg},
    ]
    reply = await llm.ainvoke(messages)
    return {"messages": [{"role": "assistant", "content": reply.content}]}



async def business_agent(specs: AgentState, advice: type[BusinessAdvice], llm):
    ai_request = llm.with_structured_output(advice)
    last_message = specs["messages"][-1]
    messages = [
        {
            "role": "system",
            "content": """You are a pragmatic business strategist and startup advisor. Focus on helping the user build, validate, and scale their business effectively.
        Provide actionable, structured advice on business models, market validation, customer acquisition, monetization, operations, and strategy.
        Highlight key risks, unit economics, and trade-offs rather than giving generic motivation.
        If critical context is missing (such as target audience, stage, or budget), ask 1-2 focused clarifying questions after giving your initial framework.""",
        },
        {"role": "user", "content": last_message.content},
    ]
    reply: BusinessAdvice = await ai_request.ainvoke(messages)
    steps_text = "\n".join(f"- {step}" for step in reply.action_steps)
    risks_text = "\n".join(f"- {risk}" for risk in reply.key_risks_in_actions)
    formatted_response = (
        f"**The nearest steps:**\n{steps_text}\n\n"
        f"**Key risks:**\n{risks_text}"
    )

    return {
        "messages": [
            {
                "role": "assistant",
                "content": formatted_response,
            }
        ]
    }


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
