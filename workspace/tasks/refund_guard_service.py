import os
from asyncio import tools
from contextlib import asynccontextmanager
from functools import partial
from typing import TypedDict, Annotated, Optional

from fastapi import FastAPI
from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.constants import START
from langgraph.graph import add_messages, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt
from pyparsing import actions

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator
from workspace.tasks.projects.interrupt_psql_agent_service import lifespan


class RefundState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    approved: Optional[bool]
    reviewer_note: Optional[str]


@tool
async def calc_refund_amount(item_price: float,
                             quantity: int,
                             shipping_cost: float,
                             restocking_fee_percent: float = 0.0) -> dict:
    if quantity < 0:
        raise ValueError("quantity must be positive!")
    if quantity == 0:
        return {
            "subtotal": 0.0,
            "restocking_fee": 0.0,
            "total_refund": 0.0
        }
    if shipping_cost <= 0 and item_price <= 0 <= 0:
        raise ValueError("item_price, quantity and shipping_cost must be positive!")
    subtotal = round(item_price * quantity, 2)
    restocking_fee = round(subtotal * (restocking_fee_percent / 100), 2)
    total_refund = round(subtotal - restocking_fee, 2)
    return {
        "subtotal": subtotal,
        "restocking_fee": restocking_fee,
        "total_refund": max(0.0, total_refund)
    }



@tool
async def check_refund_policy(days_since_purchase: int,
                              item_opened: bool,
                              total_refund: float) -> dict:
    risk = ""
    reason = ""
    if days_since_purchase < 0:
        raise ValueError("days_since_purchase must be positive!")
    elif days_since_purchase > 30:
        reason = "Window expired!"
        eligible = True
    elif item_opened and total_refund > 150:
        eligible = True
        risk = "high"
    elif total_refund > 100:
        eligible = True
        risk = "medium"
    else:
        eligible = True
        risk = "low"

    return {
        "eligible":eligible,
        "risk":risk,
        "reason":reason
    }

async def human_approval_node(state: RefundState):
    last_message = next(
        (msg for msg in reversed(state["messages"])
         if isinstance(msg, AIMessage)
         ), None
    )
    summary = last_message.content if last_message else "Ready for final confirmation"
    filtered_summary = extract_text(summary)



    decision = interrupt({
        "action": "decide_refund",
        "summary": filtered_summary
    })
    is_approved = bool(decision and decision.get("approved") is True)
    reviewer_note = str(decision.get("note", "")) if isinstance(decision, dict) else ""
    return {
        "is_approved":is_approved,
        "messages": [
            HumanMessage(content="APPROVED" if is_approved else "REJECTED")
        ]

    }


TOOLS = [calc_refund_amount, check_refund_policy]
def build_refund_graph(llm, checkpointer):
     llm_with_tools = llm.bind_tools(TOOLS)
     SYSTEM_PROMPT = """
     You are a Refund Risk Auditor for an e-commerce platform.
     Your job is to evaluate a customer's refund request strictly using the provided tools for all calculations and checks.
     Never do arithmetic in your head and never invent numbers.

     Workflow:
     1. Always call `calc_refund_amount` to compute the final refund total.
     2. Always call `check_refund_policy` to verify whether the order is eligible for a refund.
     3. If the refund amount is greater than 100 or the policy check flags high risk, explicitly state the reason in your final summary.
     4. Return a short, structured audit summary with:
        - Order ID
        - Eligibility status
        - Breakdown of the refund calculation
        - Risk level (low / medium / high)
        - Recommendation (approve / reject / manual_review)

     Write the final summary in the same language as the user's request.
     """

     async def build_agent(state: RefundState):
         response = await llm_with_tools.ainvoke(
             [
                 {
                     "role":"system",
                     "content":SYSTEM_PROMPT
                 },
                 *state["messages"]
             ]
         )
         return {
             "messages":[response]
         }
     async def route_after_agent(state: RefundState):
         last_msg = state["messages"][-1]
         if getattr(last_msg, "tool_calls", None):
             return "tools"
         return "approval"


     graph = StateGraph(llm_with_tools)
     graph.add_node("agent", partial(build_agent))
     graph.add_node("tools", partial(ToolNode, handle_tool_errors=True))
     graph.add_node("approval", partial(human_approval_node, handle_tool_errors=True))


     graph.add_edge(START, "agent")
     graph.add_edge("tools", "agent")
     graph.add_conditional_edges("approval", route_after_agent, {
         "tools":"tools",
         "approval":"approval"
     })
     return graph.compile(checkpointer=checkpointer)




DB_URI = "postgresql://root:1111@localhost:5432/ml_example"
MODEL = "google_genai:gemini-3.5-flash-lite"

@asynccontextmanager
async def lifespan(app: FastAPI):
    api_key = (
        key_validator.check_key()
        or os.getenv("GEMINI_API_KEY")
    )
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY or GEMINI_API_KEY in .env or environment")

    llm = init_chat_model(MODEL, api_key=api_key, timeout=30, max_retries=2)
    async with AsyncPostgresSaver.from_conn_string(DB_URI) as checkpointer:
        await checkpointer.setup()
        app.state.graph = build_refund_graph(llm, checkpointer)
        yield

app = FastAPI(lifespan=lifespan)
