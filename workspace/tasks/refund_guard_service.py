import json
import os
from contextlib import asynccontextmanager
from typing import Annotated, Optional, TypedDict

import uvicorn
from fastapi import FastAPI, HTTPException
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.constants import END, START
from langgraph.graph import StateGraph, add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator


class RefundState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    is_approved: Optional[bool]
    reviewer_note: Optional[str]


@tool
async def calc_refund_amount(
        item_price: float,
        quantity: int,
        shipping_cost: float,
        restocking_fee_percent: float = 0.0,
) -> dict:
    """Calculate refund subtotal, restocking fee, and total refund amount."""
    if quantity < 0 or item_price < 0 or shipping_cost < 0:
        raise ValueError("item_price, quantity and shipping_cost must be non-negative!")
    if not (0 <= restocking_fee_percent <= 100):
        raise ValueError("restocking_fee_percent must be between 0 and 100!")
    if quantity == 0:
        return {
            "subtotal": 0.0,
            "restocking_fee": 0.0,
            "total_refund": 0.0,
        }
    subtotal = round(item_price * quantity, 2)
    restocking_fee = round(subtotal * (restocking_fee_percent / 100), 2)
    total_refund = max(0.0, round(subtotal - restocking_fee, 2))
    return {
        "subtotal": subtotal,
        "restocking_fee": restocking_fee,
        "total_refund": total_refund,
    }


@tool
async def check_refund_policy(
        days_since_purchase: int,
        item_opened: bool,
        total_refund: float,
) -> dict:
    """Check refund eligibility and risk level based on policy rules."""
    reason = ""
    if days_since_purchase < 0:
        raise ValueError("days_since_purchase must be non-negative!")
    elif days_since_purchase > 30:
        eligible = False
        risk = "high"
        reason = "Window expired!"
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
        "reason": reason,
    }


async def human_approval_node(state: RefundState):
    last_message = next(
        (msg for msg in reversed(state["messages"]) if isinstance(msg, AIMessage)),
        None,
    )
    summary = last_message.content if last_message else "Ready for final confirmation"
    filtered_summary = extract_text(summary)

    decision = interrupt(
        {
            "action": "decide_refund",
            "summary": filtered_summary,
        }
    )
    is_approved = bool(decision and decision.get("approved") is True)
    reviewer_note = str(decision.get("note", "")) if isinstance(decision, dict) else ""
    return {
        "is_approved": is_approved,
        "reviewer_note": reviewer_note,
        "messages": [
            HumanMessage(
                content=(
                    f"{'APPROVED' if is_approved else 'REJECTED'}"
                    f"{f': {reviewer_note}' if reviewer_note else ''}"
                )
            )
        ],
    }


TOOLS = [calc_refund_amount, check_refund_policy]


def build_refund_graph(llm, checkpointer):
    llm_with_tools = llm.bind_tools(TOOLS)
    SYSTEM_PROMPT = """
You are a Refund Risk Auditor for an e-commerce platform.
Your job is to evaluate a customer's refund request strictly using the provided tools for all calculations and checks.
Never do arithmetic in your head and never invent numbers.

Workflow:
1. FIRST, always call `calc_refund_amount` to compute the final refund total.
2. THEN, always call `check_refund_policy` using the exact `total_refund` returned by `calc_refund_amount`.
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
                {"role": "system", "content": SYSTEM_PROMPT},
                *state["messages"],
            ]
        )
        return {"messages": [response]}

    def route_after_agent(state: RefundState):
        last_msg = state["messages"][-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "approval"

    graph = StateGraph(RefundState)
    graph.add_node("agent", build_agent)
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    graph.add_node("approval", human_approval_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "tools": "tools",
            "approval": "approval",
        },
    )
    graph.add_edge("tools", "agent")
    graph.add_edge("approval", END)
    return graph.compile(checkpointer=checkpointer)


def sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_graph(graph, payload: HumanMessage | Command, thread_id: str):
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 20,
    }
    # payload — это HumanMessage (пришло из /refund/stream):
    graph_input = (
        {"messages": [payload]} if isinstance(payload, HumanMessage) else payload
    )

    # События выполнения графа в реальном времени (v2-формат LangGraph).
    async for event in graph.astream_events(graph_input, config=config, version="v2"):
        # event -  словарь телеметрии от astream_events (event, name, data, metadata)

        # Тип события: поток LLM, старт/конец тула, вход/выход из цепочки/узла).
        action = event["event"]  # on_chat_model_stream,  on_tool_start, on_chat_model_start
        print(f"action type: {action}")

        if action == "on_chat_model_stream":
            # Фрагмент AIMessageChunk внутри on_chat_model_stream (может содержать текст, блоки, tool_calls или быть пустым).
            chunk = event["data"]["chunk"]
            print(f"chunk type: {chunk}")

            # Приводим content к чистой строке (убираем метаданные/сигнатуры провайдера).
            text = extract_text(getattr(chunk, "content", None))
            if text:
                yield sse_event("token", {"text": text})

        elif action == "on_tool_start":
            # Инструмент начал работу; event["name"] — имя тула, input — аргументы вызова.
            yield sse_event(
                "tool_start",
                {
                    "tool": event["name"],
                    "input": event["data"].get("input")
                },
            )

        elif action == "on_tool_end":
            # Инструмент завершил работу.
            yield sse_event("tool_end",
                            {
                                "tool": event["name"]
                            }
                        )

    # Актуальный снимок из Postgres checkpointer: нужен, чтобы понять — пауза это или финал.
    state = await graph.aget_state(config)
    print(f"state type: {state}")

    # Собираем полезные нагрузки всех активных interrupt() из незавершённых задач.
    interrupts = []
    for task in state.tasks:  # задача узла (например, approval)
        for intr in getattr(task, "interrupts", ()):  # конкретное прерывание внутри задачи
            interrupts.append(intr.value)  # словарь вида {"action": ..., "summary": ...}

    if interrupts:
        # Граф ждёт /refund/resume с Command(resume=...).
        yield sse_event(
            "interrupt",
            {"thread_id": thread_id, "interrupts": interrupts},
        )
    else:
        # Граф дошёл до END; отдаём итог решения ревьюера из RefundState.
        yield sse_event(
            "done",
            {
                "thread_id": thread_id,
                "is_approved": state.values.get("is_approved"),
                "reviewer_note": state.values.get("reviewer_note"),
            },
        )


DB_URI = "postgresql://root:1111@localhost:5432/ml_example"
MODEL = "google_genai:gemini-3.5-flash-lite"


@asynccontextmanager
async def lifespan(app: FastAPI):
    api_key = key_validator.check_key() or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY or GEMINI_API_KEY in .env or environment")

    llm = init_chat_model(MODEL, api_key=api_key, timeout=30, max_retries=2)
    # создаем connection с psql сервером через контекстный мэнэджер
    async with AsyncPostgresSaver.from_conn_string(DB_URI) as db_saver:
        # создаем таблицу для состояний графа
        await db_saver.setup()
        app.state.graph = build_refund_graph(llm, db_saver)
        yield


app = FastAPI(lifespan=lifespan)


class RefundRequest(BaseModel):
    thread_id: str = Field(..., description="Thread ID")
    prompt: str = Field(..., min_length=25, max_length=500, description="Prompt")


class ResumeRequest(BaseModel):
    thread_id: str = Field(..., description="Thread ID")
    is_approved: bool = Field(default=False, description="Is this refund?")
    note: str = Field(default="", description="Optional reviewer note")


@app.post("/refund/stream")
async def refund_graph(req: RefundRequest):
    if not req.thread_id.strip():
        raise HTTPException(status_code=400, detail="Thread ID not set")
    return StreamingResponse(
        stream_graph(app.state.graph, HumanMessage(content=req.prompt), req.thread_id),
        media_type="text/event-stream",
    )


@app.post("/refund/resume")
async def resume_graph(req: ResumeRequest):
    if not req.thread_id.strip():
        raise HTTPException(status_code=400, detail="Thread ID not set")
    cmd = Command(resume={"approved": req.is_approved, "note": req.note})
    return StreamingResponse(
        stream_graph(app.state.graph, cmd, req.thread_id),
        media_type="text/event-stream",
    )


if __name__ == "__main__":
    uvicorn.run(
        "workspace.tasks.refund_guard_service:app",
        host="0.0.0.0",
        port=8001,
        reload=True,
    )
