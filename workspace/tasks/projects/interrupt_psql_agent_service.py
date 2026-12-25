import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated, Optional, TypedDict

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.constants import END, START
from langgraph.graph import StateGraph, add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from workspace.answer_validator import extract_text
from workspace.scripts import key_validator

logger = logging.getLogger("trip_audit_service")
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

DB_URI = os.getenv(
    "AUDIT_DB_URI",
    "postgresql://root:1111@localhost:5432/ml_example",
)
MODEL = os.getenv("AUDIT_MODEL", "google_genai:gemini-3.5-flash-lite")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8081"))
RECURSION_LIMIT = int(os.getenv("GRAPH_RECURSION_LIMIT", "20"))

SYSTEM_PROMPT = (
    "You are a trip budget auditor. Always use the provided tools for all "
    "cost calculations. Never do arithmetic in your head or invent numbers. "
    "Return a concise, structured summary in the user's language."
)

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}


class AuditState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    approved: Optional[bool]
    reviewer_note: Optional[str]


@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> dict:
    """Calculate hotel cost for a trip."""
    if nights <= 0:
        raise ValueError("nights must be greater than 0")
    if price_per_night < 0:
        raise ValueError("price_per_night must be non-negative")
    return {"stay_cost": round(nights * price_per_night, 2)}


@tool
async def calc_transport_cost(people: int, ticket_price_per_person: float) -> dict:
    """Calculate round-trip or segment transport cost for all travelers."""
    if people <= 0:
        raise ValueError("people must be greater than 0")
    if ticket_price_per_person < 0:
        raise ValueError("ticket_price_per_person must be non-negative")
    return {"transport_cost": round(people * ticket_price_per_person, 2)}


@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> dict:
    """Calculate food cost including 1 buffer day."""
    if people <= 0 or days <= 0:
        raise ValueError("people and days must be greater than 0")
    if daily_per_person < 0:
        raise ValueError("daily_per_person must be non-negative")
    return {
        "buffer_days": days + 1,
        "food_cost": round(people * daily_per_person * (days + 1), 2),
    }


TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]


def _extract_clean_text(content: object) -> str:
    try:
        cleaned = extract_text(content)
        return cleaned if isinstance(cleaned, str) else ""
    except Exception:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
            return "".join(parts)
        return ""


async def human_approval_node(state: AuditState) -> dict:
    """Pause graph execution in PostgreSQL until a reviewer approves or rejects."""
    last_ai = next(
        (m for m in reversed(state["messages"]) if isinstance(m, AIMessage)),
        None,
    )
    summary = _extract_clean_text(last_ai.content) if last_ai else "Ready for final confirmation"

    decision = interrupt(
        {
            "action": "publish_audit_report",
            "summary": summary,
        }
    )

    approved = bool(isinstance(decision, dict) and decision.get("approved") is True)
    reviewer_note = str(decision.get("note", "")).strip() if isinstance(decision, dict) else ""

    return {
        "approved": approved,
        "reviewer_note": reviewer_note,
        "messages": [
            HumanMessage(
                content=(
                    f"{'APPROVED' if approved else 'REJECTED'}"
                    f"{f': {reviewer_note}' if reviewer_note else ''}"
                )
            )
        ],
    }


def build_audit_graph(llm, checkpointer):
    llm_with_tools = llm.bind_tools(TOOLS)

    async def agent_node(state: AuditState) -> dict:
        response = await llm_with_tools.ainvoke(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                *state["messages"],
            ]
        )
        return {"messages": [response]}

    def route_after_agent(state: AuditState) -> str:
        messages = state.get("messages") or []
        if not messages:
            return "approval"
        last_msg = messages[-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "approval"

    builder = StateGraph(AuditState)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    builder.add_node("approval", human_approval_node)

    builder.add_edge(START, "agent")
    builder.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "tools": "tools",
            "approval": "approval",
        },
    )
    builder.add_edge("tools", "agent")
    builder.add_edge("approval", END)
    return builder.compile(checkpointer=checkpointer)


class StartRequest(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=128)
    prompt: str = Field(..., min_length=10, max_length=2000)


class ResumeRequest(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=128)
    approved: bool = Field(default=False)
    note: str = Field(default="", max_length=500)


def sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_graph(graph, payload: HumanMessage | Command, thread_id: str):
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": RECURSION_LIMIT,
    }

    if isinstance(payload, HumanMessage):
        graph_input: dict | Command = {
            "messages": [payload]
        }
    elif isinstance(payload, Command):
        graph_input = payload
    else:
        raise TypeError(f"Unsupported graph payload type: {type(payload).__name__}")

    try:
        async for event in graph.astream_events(graph_input, config=config, version="v2"):
            kind = event.get("event")
            if kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                text = _extract_clean_text(getattr(chunk, "content", None))
                if text:
                    yield sse_event("token", {"text": text})
            elif kind == "on_tool_start":
                yield sse_event(
                    "tool_start",
                    {
                        "tool": event.get("name"),
                        "input": event.get("data", {}).get("input"),
                    },
                )
            elif kind == "on_tool_end":
                yield sse_event("tool_end", {"tool": event.get("name")})

        state = await graph.aget_state(config)
        interrupts = [
            intr.value
            for task in (state.tasks or ())
            for intr in getattr(task, "interrupts", ())
        ]

        if interrupts:
            yield sse_event(
                "interrupt",
                {"thread_id": thread_id, "interrupts": interrupts},
            )
        else:
            yield sse_event(
                "done",
                {
                    "thread_id": thread_id,
                    "approved": state.values.get("approved"),
                    "reviewer_note": state.values.get("reviewer_note"),
                },
            )
    except Exception:
        logger.exception("SSE stream failed for thread_id=%s", thread_id)
        yield sse_event(
            "error",
            {"thread_id": thread_id, "message": "Internal audit stream error"},
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    api_key = key_validator.check_key() or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY or GEMINI_API_KEY in .env or environment")

    llm = init_chat_model(MODEL, api_key=api_key, timeout=30, max_retries=2)
    async with AsyncPostgresSaver.from_conn_string(DB_URI) as checkpointer:
        await checkpointer.setup()
        app.state.graph = build_audit_graph(llm, checkpointer)
        logger.info("Audit graph initialized with model=%s", MODEL)
        yield


app = FastAPI(title="Trip Budget Audit Service", lifespan=lifespan)


@app.get("/healthz")
async def healthz() -> dict:
    ready = getattr(app.state, "graph", None) is not None
    if not ready:
        raise HTTPException(status_code=503, detail="Graph not ready")
    return {"status": "ok"}


@app.post("/audit/stream")
async def audit_stream(req: StartRequest):
    thread_id = req.thread_id.strip()
    if not thread_id:
        raise HTTPException(status_code=400, detail="thread_id must not be blank")
    return StreamingResponse(
        stream_graph(app.state.graph, HumanMessage(content=req.prompt.strip()), thread_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@app.post("/audit/resume")
async def audit_resume(req: ResumeRequest):
    thread_id = req.thread_id.strip()
    if not thread_id:
        raise HTTPException(status_code=400, detail="thread_id must not be blank")
    cmd = Command(resume={"approved": req.approved, "note": req.note.strip()})
    return StreamingResponse(
        stream_graph(app.state.graph, cmd, thread_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )

if __name__ == "__main__":
    uvicorn.run(
        "workspace.tasks.projects.interrupt_psql_agent_service:app",
        host=HOST,
        port=PORT,
        reload=False,
    )