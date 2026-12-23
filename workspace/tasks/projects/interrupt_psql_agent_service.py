import json
import os
from contextlib import asynccontextmanager
from functools import partial
from typing import Annotated, TypedDict

import uvicorn
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.constants import END, START
from langgraph.graph import StateGraph, add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from workspace.scripts import key_validator

DB_URI = "postgresql://root:1111@localhost:5432/ml_example"
MODEL = "google_genai:gemini-3.5-flash-lite"


class AuditState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    approved: bool


@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Calculate hotel cost."""
    if nights <= 0 or price_per_night < 0:
        raise ValueError("Invalid stay parameters")
    return round(nights * price_per_night, 2)


@tool
async def calc_transport_cost(people: int, ticket_price_per_person: float) -> float:
    """Calculate transport cost."""
    if people <= 0 or ticket_price_per_person < 0:
        raise ValueError("Invalid transport parameters")
    return round(people * ticket_price_per_person, 2)


@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> float:
    """Calculate food cost with +1 buffer day."""
    if people <= 0 or days <= 0 or daily_per_person < 0:
        raise ValueError("Invalid food parameters")
    return round(people * daily_per_person * (days + 1), 2)


TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]


async def human_approval_node(state: AuditState):
    """Пауза перед финальным подтверждением/отправкой отчёта."""

    # 1) reversed(state["messages"]) - берёт весь список сообщений (там могут быть HumanMessage, AIMessage, ToolMessage)
    # и разворачивает его с конца, чтобы начать поиск с самого свежего сообщения.
    # 2) Генератор (m for m in ... if isinstance(m, AIMessage)) по очереди достаёт сообщения и фильтрует их по типу AiMessage
    # 3) next(..., None) — берёт первый подходящий элемент (то есть самый последний AIMessage в истории)
    # и сразу останавливается, не дочитывая остаток. Если ни одного AIMessage нет — возвращает None.
    last_ai = next(
        (m for m in reversed
        (state["messages"]) if isinstance(m, AIMessage)), None
    )
    summary = last_ai.content if last_ai else "Ready for final confirmation"

    # Граф сохранит состояние в Postgres и остановится до /resume
    decision = interrupt({
        "action": "publish_audit_report",
        "summary": summary,
    })

    approved = bool(decision and decision.get("approved") is True)
    return {
        "approved": approved,
        "messages": [
            HumanMessage(content="APPROVED" if approved else "REJECTED")
        ],
    }


def build_audit_graph(llm, checkpointer):
    llm_with_tools = llm.bind_tools(TOOLS)

    async def agent_node(state: AuditState):
        response = await llm_with_tools.ainvoke(
            [
                {
                    "role": "system",
                    "content": "You are a trip budget auditor. Use tools for math."
                },
                *state["messages"],
            ]
        )
        return {
            "messages": [response]
        }

    def route_after_agent(state: AuditState):
        last_msg = state["messages"][-1]
        # если last_msg == "tool_calls" -> tools, иначе None -> "approval"
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "approval"

    builder = StateGraph(AuditState)
    builder.add_node("agent", partial(agent_node))
    builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    builder.add_node("approval", partial(human_approval_node))

    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", route_after_agent, {
        "tools": "tools",
        "approval": "approval",
    })
    builder.add_edge("tools", "agent")
    builder.add_edge("approval", END)

    return builder.compile(checkpointer=checkpointer)


class StartRequest(BaseModel):
    thread_id: str
    prompt: str


class ResumeRequest(BaseModel):
    thread_id: str
    approved: bool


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
        app.state.graph = build_audit_graph(llm, checkpointer)
        yield

app = FastAPI(lifespan=lifespan)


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


@app.post("/audit/stream")
async def audit_stream(req: StartRequest):
    return StreamingResponse(
        stream_graph(app.state.graph, HumanMessage(content=req.prompt), req.thread_id),
        media_type="text/event-stream",
    )


@app.post("/audit/resume")
async def audit_resume(req: ResumeRequest):
    cmd = Command(resume={"approved": req.approved})
    return StreamingResponse(
        stream_graph(app.state.graph, cmd, req.thread_id),
        media_type="text/event-stream",
    )

if __name__ == "__main__":
    uvicorn.run(
        "workspace.tasks.interrupt_psql_agent_service:app",
        host="0.0.0.0",
        port=8081,
        reload=True,
    )
