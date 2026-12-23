from asyncio import tools
from typing import TypedDict, Annotated, Optional

from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.graph import add_messages
from langgraph.types import interrupt
from pyparsing import actions

from workspace.answer_validator import extract_text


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