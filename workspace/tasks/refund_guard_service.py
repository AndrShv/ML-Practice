import json
import os
from contextlib import asynccontextmanager
from functools import partial
from typing import TypedDict, Annotated, Optional

import uvicorn
from fastapi import FastAPI
from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.constants import START, END
from langgraph.graph import add_messages, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt, Command
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator


class RefundState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    is_approved: Optional[bool]
    reviewer_note: Optional[str]


@tool
async def calc_refund_amount(item_price: float,
                             quantity: int,
                             shipping_cost: float,
                             restocking_fee_percent: float = 0.0) -> dict:
    """Calculate refund subtotal, restocking fee, and total refund amount."""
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
    """Check refund eligibility and risk level based on policy rules."""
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
        "eligible": eligible,
        "risk": risk,
        "reason": reason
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
        "is_approved": is_approved,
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
                    "role": "system",
                    "content": SYSTEM_PROMPT
                },
                *state["messages"]
            ]
        )
        return {
            "messages": [response]
        }

    def route_after_agent(state: RefundState):
        last_msg = state["messages"][-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "approval"

    graph = StateGraph(RefundState)
    graph.add_node("agent", partial(build_agent))
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    graph.add_node("approval", partial(human_approval_node))

    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "tools": "tools",
            "approval": "approval"
        },
    )
    graph.add_edge("tools", "agent")
    graph.add_edge("approval", END)
    return graph.compile(checkpointer=checkpointer)

def sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_graph(graph, payload: HumanMessage | Command, thread_id: str):
    # Конфиг для чекпоинтера в Postgres: thread_id изолирует диалог, recursion_limit защищает от бесконечных циклов.
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 20,
    }
    # Для нового сообщения передаём dict состояния, для возобновления после interrupt() — сам Command(resume=...).
    graph_input = (
        {"messages": [payload]} if isinstance(payload, HumanMessage) else payload
    )

    # Слушаем внутренние события графа в реальном времени и прокидываем клиенту только нужные в SSE-формате.
    async for ev in graph.astream_events(graph_input, config=config, version="v2"):
        kind = ev["event"]
        if kind == "on_chat_model_stream":
            # Очередной кусок ответа от LLM (токен/блок).
            chunk = ev["data"]["chunk"]
            if getattr(chunk, "content", None):
                yield sse_event("token", {"text": str(chunk.content)})
        elif kind == "on_tool_start":
            # Граф начал выполнение инструмента (tool) с переданными аргументами.
            yield sse_event(
                "tool_start",
                {"tool": ev["name"], "input": ev["data"].get("input")},
            )
        elif kind == "on_tool_end":
            # Инструмент завершил работу.
            yield sse_event("tool_end", {"tool": ev["name"]})

    # После завершения стрима сам astream_events не гарантирует, дошёл ли граф до END или встал на паузу.
    # Запрашиваем актуальный снимок состояния из Postgres checkpointer.
    state = await graph.aget_state(config)

    # Собираем все активные прерывания из незавершённых задач графа.
    # 1) state.tasks — берёт все задачи, которые остались активными/незавершёнными на последнем шаге графа.
    # 2) getattr(task, "interrupts", ()) — безопасно достаёт кортеж прерываний у конкретной задачи (если их нет — пустой ()).
    # 3) interrupts.append(intr.value) — забирает полезную нагрузку из каждого interrupt({...}), чтобы отдать её фронту.
    interrupts = []
    for task in state.tasks:
        for intr in getattr(task, "interrupts", ()):
            interrupts.append(intr.value)

    # Если прерывания есть — граф ждёт подтверждения человека через /resume; иначе — завершил выполнение.
    if interrupts:
        yield sse_event(
            "interrupt",
            {"thread_id": thread_id, "interrupts": interrupts},
        )
    else:
        yield sse_event(
            "done",
            {"thread_id": thread_id, "approved": state.values.get("approved")},
        )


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


class RefundRequest(BaseModel):
    thread_id: str = Field(..., description="Thread ID")
    prompt: str = Field(..., min_length=25, max_length=500, description="Prompt")


class ResumeRequest(BaseModel):
    thread_id: str = Field(..., description="Thread ID")
    is_approved: bool = Field(default=False, description="Is this refund?")


class ThreadNotSetException(BaseException):
    def __init__(self, status_code: int, msg: str):
        self.msg = msg
        self.status_code = status_code
        super().__init__(f"[{status_code}] {msg}")


@app.post("/refund/stream")
async def refund_graph(req: RefundRequest):
    if req.thread_id == "":
        raise ThreadNotSetException(
            status_code=400,
            msg="Thread ID not set"
        )
    return StreamingResponse(
        stream_graph(app.state.graph, HumanMessage(content=req.prompt), req.thread_id),
        media_type="text/event-stream",
    )


@app.post("/refund/resume")
async def resume_graph(req: ResumeRequest):
    if req.thread_id == "":
        raise ThreadNotSetException(
            status_code=400,
            msg="Thread ID not set"
        )
    cmd = Command(resume={"approved": req.is_approved})
    return StreamingResponse(
        stream_graph(app.state.graph, cmd, req.thread_id),
        media_type="text/event-stream",
    )


if __name__ == "__main__":
    uvicorn.run("workspace.tasks.refund_guard_service:app",
                host="0.0.0.0",
                port=8001,
                reload=True)
