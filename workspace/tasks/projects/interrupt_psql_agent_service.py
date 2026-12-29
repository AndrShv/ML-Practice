import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Annotated, TypedDict
import dspy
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
DSPY_MODEL = "gemini/gemini-3.5-flash-lite"
DSPY_ARTIFACT_PATH = os.getenv("DSPY_AUDIT_ARTIFACT")  # опционально: путь к скомпилированному JSON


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


class AuditReportSig(dspy.Signature):
    """Формирует краткий финансовый аудит поездки на основе расчётов инструментов."""
    trip_request: str = dspy.InputField()
    tool_outputs: str = dspy.InputField()
    risks: list[str] = dspy.OutputField(desc="Аномалии, лимиты, валютные риски")
    verdict: str = dspy.OutputField(desc="Короткий итог для human approval")


class TripAuditorModule(dspy.Module):
    """Модуль DSPy для формирования структурированного аудита бюджета поездки."""
    def __init__(self, lm: dspy.LM | None = None, artifact_path: str | None = None):
        super().__init__()
        self.lm = lm
        self.auditor = dspy.ChainOfThought(AuditReportSig)
        if artifact_path:
            self.load(artifact_path)

    def forward(self, trip_request: str, tool_outputs: str) -> dspy.Prediction:
        if self.lm is not None:
            with dspy.context(lm=self.lm):
                return self.auditor(
                    trip_request=trip_request,
                    tool_outputs=tool_outputs,
                )
        return self.auditor(
            trip_request=trip_request,
            tool_outputs=tool_outputs,
        )

    async def aforward_safe(
        self,
        trip_request: str,
        tool_outputs: str,
        fallback_summary: str = "",
    ) -> tuple[str, list[str], str]:
        """Асинхронный вызов с безопасным фолбэком для LangGraph/FastAPI."""
        try:
            pred = await asyncio.to_thread(
                self,
                trip_request=trip_request,
                tool_outputs=tool_outputs,
            )
            raw_risks = getattr(pred, "risks", None) or []
            if isinstance(raw_risks, str):
                risks = [r.strip() for r in raw_risks.splitlines() if r.strip()]
            else:
                risks = [str(r).strip() for r in raw_risks if str(r).strip()]

            verdict = str(getattr(pred, "verdict", "") or "").strip()
            formatted = self.format_report(
                base_summary=fallback_summary,
                verdict=verdict,
                risks=risks,
            )
            return formatted, risks, verdict
        except Exception as exc:
            risks = [f"DSPy audit fallback: {exc}"]
            verdict = "Требуется ручная проверка (DSPy не вернул валидный отчёт)"
            formatted = self.format_report(
                base_summary=fallback_summary,
                verdict=verdict,
                risks=risks,
            )
            return formatted, risks, verdict

    @staticmethod
    def format_report(base_summary: str, verdict: str, risks: list[str]) -> str:
        """Собирает итоговый текст для AIMessage и interrupt summary."""
        parts: list[str] = []
        if base_summary.strip():
            parts.append(base_summary.strip())
        if verdict:
            parts.append(f"Verdict: {verdict}")
        risks_text = ", ".join(risks) if risks else "none"
        parts.append(f"Risks: {risks_text}")
        return "\n\n".join(parts)

    def save_compiled(self, path: str) -> None:
        """Сохраняет скомпилированные промпты/демонстрации."""
        self.save(path)


async def human_approval_node(state: AuditState):
    """Пауза перед финальным подтверждением/отправкой отчёта."""
    last_ai = next(
        (m for m in reversed(state["messages"]) if isinstance(m, AIMessage)),
        None,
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


def build_audit_graph(llm, checkpointer, auditor: TripAuditorModule):
    llm_with_tools = llm.bind_tools(TOOLS)

    async def agent_node(state: AuditState):
        messages = state["messages"]
        response = await llm_with_tools.ainvoke(
            [
                {
                    "role": "system",
                    "content": "You are a trip budget auditor. Use tools for math.",
                },
                *messages,
            ]
        )

        # Когда инструменты больше не нужны — формируем структурированный аудит через DSPy
        if not getattr(response, "tool_calls", None):
            first_human = next(
                (m.content for m in messages if isinstance(m, HumanMessage)),
                "",
            )
            tool_ctx = "\n".join(
                f"{getattr(m, 'name', 'tool')}: {m.content}"
                for m in messages
                if getattr(m, "type", None) == "tool"
            )
            formatted, _, _ = await auditor.aforward_safe(
                trip_request=str(first_human),
                tool_outputs=tool_ctx or str(response.content),
                fallback_summary=str(response.content),
            )
            response = AIMessage(content=formatted)

        return {"messages": [response]}

    def route_after_agent(state: AuditState):
        last_msg = state["messages"][-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "approval"

    builder = StateGraph(AuditState)
    builder.add_node("agent", partial(agent_node))
    builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    builder.add_node("approval", partial(human_approval_node))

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
    thread_id: str
    prompt: str


class ResumeRequest(BaseModel):
    thread_id: str
    approved: bool


@asynccontextmanager
async def lifespan(app: FastAPI):
    api_key = key_validator.check_key() or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY or GEMINI_API_KEY in .env or environment")

    llm = init_chat_model(MODEL, api_key=api_key, timeout=30, max_retries=2)
    dspy_lm = dspy.LM(DSPY_MODEL, api_key=api_key)
    auditor = TripAuditorModule(lm=dspy_lm, artifact_path=DSPY_ARTIFACT_PATH)

    async with AsyncPostgresSaver.from_conn_string(DB_URI) as checkpointer:
        await checkpointer.setup()
        app.state.graph = build_audit_graph(llm, checkpointer, auditor)
        yield


app = FastAPI(lifespan=lifespan)


def sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_graph(graph, payload: HumanMessage | Command, thread_id: str):
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 20,
    }
    graph_input = (
        {"messages": [payload]} if isinstance(payload, HumanMessage) else payload
    )

    async for ev in graph.astream_events(graph_input, config=config, version="v2"):
        kind = ev["event"]
        if kind == "on_chat_model_stream":
            chunk = ev["data"]["chunk"]
            if getattr(chunk, "content", None):
                yield sse_event("token", {"text": str(chunk.content)})
        elif kind == "on_tool_start":
            yield sse_event(
                "tool_start",
                {"tool": ev["name"], "input": ev["data"].get("input")},
            )
        elif kind == "on_tool_end":
            yield sse_event("tool_end", {"tool": ev["name"]})

    state = await graph.aget_state(config)

    interrupts = []
    for task in state.tasks:
        for intr in getattr(task, "interrupts", ()):
            interrupts.append(intr.value)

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

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if __name__ == "__main__":
    uvicorn.run(
        "workspace.tasks.projects.interrupt_psql_agent_service:app",
        host="0.0.0.0",
        port=8081,
        reload=True,
        reload_dirs=[str(PROJECT_ROOT / "workspace")],
    )