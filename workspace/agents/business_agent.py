from workspace.dto.agent_dto import AgentState


async def business_agent(specs: AgentState, llm):
    last_message = specs["messages"][-1]
    messages = [
        {
            "role": "system",
            "content": """You are a pragmatic business strategist and startup advisor. Focus on helping the user build, validate, and scale their business effectively.
    Provide actionable, structured advice on business models, market validation, customer acquisition, monetization, operations, and strategy.
    Highlight key risks, unit economics, and trade-offs rather than giving generic motivation.
    If critical context is missing (such as target audience, stage, or budget), ask 1-2 focused clarifying questions after giving your initial framework.""",
        },
        {"role": "user", "content": last_message},
    ]
    reply = llm.ainvoke(messages)
    return {
        "role": "assistant",
        "content": reply.content,
    }
