"""HTTP API and the one page that uses it. Run with `make app`."""

import threading
import uuid
from datetime import datetime
from importlib.resources import files
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field, StrictBool

from . import db, outbox, tools
from .agent import BANGKOK, build_graph

app = FastAPI(title="sortdesk")


def _lookup(as_of: datetime, hours: int) -> list[tools.TripRisk]:
    with db.connect() as conn:
        return tools.trips_at_risk(conn, as_of, hours=hours)


def _queue(thread_id: str, message: str) -> int:
    return outbox.add(thread_id, message)


# TODO: paused approvals live in memory, so a restart forgets them. Use a Postgres
# checkpointer when that matters.
graph = build_graph(_lookup, _queue, InMemorySaver())
_approval_lock = threading.Lock()


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    as_of: datetime = Field(description="Bangkok time if no offset is given")
    hours: int = Field(default=3, ge=1, le=12)


class AskResponse(BaseModel):
    question: str
    as_of: str
    text: str
    trips: list[tools.TripRisk]
    source: str
    model: str | None
    simulated: bool
    thread_id: str
    draft: str | None  # waiting for approval when not null


class Decision(BaseModel):
    approve: StrictBool


class DecisionResponse(BaseModel):
    status: str  # approved, rejected
    outbox_id: int | None = None


def _local(ts: datetime) -> datetime:
    return ts.replace(tzinfo=BANGKOK) if ts.tzinfo is None else ts


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return files("sortdesk_app").joinpath("static/index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health() -> dict[str, Any]:
    try:
        with db.connect() as conn:
            first, last = tools.data_range(conn)
    except Exception as exc:  # the page shows this instead of a blank screen
        raise HTTPException(status_code=503, detail=f"database not ready: {type(exc).__name__}") from exc
    return {"first_cutoff": first, "last_cutoff": last, "simulated": True}


@app.post("/api/ask")
def ask(req: AskRequest) -> AskResponse:
    thread_id = uuid.uuid4().hex
    try:
        state = graph.invoke(
            {"question": req.question, "as_of": _local(req.as_of).isoformat(), "hours": req.hours},
            _config(thread_id),
        )
    except psycopg.Error as exc:  # e.g. data is being reloaded, or the 5 s limit
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return AskResponse(**state["answer"], simulated=True, thread_id=thread_id, draft=state.get("draft"))


@app.post("/api/approvals/{thread_id}")
def decide(thread_id: str, decision: Decision) -> DecisionResponse:
    """The lead's confirm or cancel for one paused answer. Each pause is decided once."""
    with _approval_lock:
        if graph.get_state(_config(thread_id)).next != ("approval",):
            raise HTTPException(status_code=404, detail="ไม่มีรายการที่รอยืนยัน")
        try:
            state = graph.invoke(Command(resume=decision.approve), _config(thread_id))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="บันทึกไม่สำเร็จ ลองถามใหม่อีกครั้ง") from exc
    if not decision.approve:
        return DecisionResponse(status="rejected")
    return DecisionResponse(status="approved", outbox_id=state["outbox_id"])


@app.get("/api/outbox")
def outbox_list() -> list[dict[str, Any]]:
    return outbox.recent()
