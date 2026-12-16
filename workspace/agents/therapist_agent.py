from typing import Any

from workspace.dto.agent_dto import AgentState


async def therapist_agent(state: AgentState, llm: Any):
    last_msg = state["messages"][-1].content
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
