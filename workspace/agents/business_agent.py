from workspace.dto.agent_dto import AgentState, BusinessAdvice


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
    reply = BusinessAdvice = await ai_request.ainvoke(messages)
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
