"""HTTP API and the one page that uses it. Run with `make app`."""

import logging
import math
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field, StrictBool

from . import db, outbox, summary, tools
from .agent import BANGKOK, Floor, State, build_graph
from .assistant import Model, ModelError, Number, gemini
from .planner import Move, after_moves

app = FastAPI(title="sortdesk")
log = logging.getLogger(__name__)


def _lookup(as_of: datetime, hours: int, limit: int) -> list[tools.TripRisk]:
    with db.connect() as conn:
        return tools.trips_at_risk(conn, as_of, hours=hours, limit=limit)


def _staffing(as_of: datetime) -> Floor:
    with db.connect() as conn:
        queues, heads = tools.queues(conn, as_of), tools.heads(conn, as_of)
        counted = tools.confirmed_moves(conn, as_of)
    confirmed = [m for moves in counted for m in moves]
    return {"queues": queues, "heads": after_moves(heads, confirmed), "confirmed": confirmed, "seen": len(counted)}


def _queue(thread_id: str, message: str, effect: outbox.Effect | None) -> int:
    return outbox.add(thread_id, message, effect)


# TODO: paused approvals live in memory, so a restart forgets them. Use a Postgres
# checkpointer when that matters.
def configured_model() -> tuple[str, Model] | None:
    """The model named in .env, or None to answer from fixed queries only."""
    key, name = os.environ.get("GEMINI_API_KEY"), os.environ.get("SORTDESK_MODEL")
    return (name, gemini(key, name)) if key and name else None


_checkpoints = InMemorySaver()
graph = build_graph(_lookup, _staffing, _queue, _checkpoints, configured_model())
# answers from fixed queries when the model cannot be reached, e.g. the free quota is used up
plain_graph = build_graph(_lookup, _staffing, _queue, _checkpoints)
NO_MODEL_NOTE = "(โมเดลตอบไม่ได้ตอนนี้ จึงตอบจากคำสั่งค้นข้อมูลแบบตายตัว)"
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
    kind: str
    numbers: list[Number]
    simulated: bool
    thread_id: str
    draft: str | None  # waiting for approval when not null


class MovesRequest(BaseModel):
    as_of: datetime = Field(description="Bangkok time if no offset is given")


class MovesResponse(BaseModel):
    as_of: str
    text: str
    moves: list[Move]
    queues: dict[str, int]
    heads: dict[str, int]
    source: str
    model: str | None
    simulated: bool
    thread_id: str
    draft: str | None


class Decision(BaseModel):
    approve: StrictBool


class DecisionResponse(BaseModel):
    status: str  # approved, rejected
    outbox_id: int | None = None


def _local(ts: datetime) -> datetime:
    return ts.replace(tzinfo=BANGKOK) if ts.tzinfo is None else ts


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}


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
    question: State = {"question": req.question, "as_of": _local(req.as_of).isoformat(), "hours": req.hours}
    try:
        try:
            state = graph.invoke(question, _config(thread_id))
        except ModelError as exc:
            log.warning("model unavailable: %s", exc)
            thread_id = uuid.uuid4().hex
            state = plain_graph.invoke(question, _config(thread_id))
            state["answer"]["text"] = f"{state['answer']['text']}\n{NO_MODEL_NOTE}"
    except psycopg.Error as exc:  # e.g. data is being reloaded, or the 5 s limit
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return AskResponse(**state["answer"], simulated=True, thread_id=thread_id, draft=state.get("draft"))


@app.post("/api/moves")
def moves(req: MovesRequest) -> MovesResponse:
    thread_id = uuid.uuid4().hex
    try:
        state = graph.invoke({"kind": "moves", "as_of": _local(req.as_of).isoformat()}, _config(thread_id))
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return MovesResponse(**state["answer"], simulated=True, thread_id=thread_id, draft=state.get("draft"))


@app.post("/api/approvals/{thread_id}")
def decide(thread_id: str, decision: Decision) -> DecisionResponse:
    """The lead's confirm or cancel for one paused answer. Each pause is decided once."""
    with _approval_lock:
        if graph.get_state(_config(thread_id)).next != ("approval",):
            raise HTTPException(status_code=404, detail="ไม่มีรายการที่รอยืนยัน")
        try:
            state = graph.invoke(Command(resume=decision.approve), _config(thread_id))
        except outbox.Stale as exc:
            detail = "กะนี้มีการยืนยันย้ายคนที่คำแนะนำนี้ไม่ได้นับ กดเสนอใหม่ด้วยเวลาหลังการยืนยันล่าสุด"
            raise HTTPException(status_code=409, detail=detail) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail="บันทึกไม่สำเร็จ ลองถามใหม่อีกครั้ง") from exc
    if not decision.approve:
        return DecisionResponse(status="rejected")
    return DecisionResponse(status="approved", outbox_id=state["outbox_id"])


@app.get("/api/summary")
def shift_summary(as_of: datetime) -> dict[str, Any]:
    """The end-of-shift summary at `as_of`. Reading only, nothing is sent."""
    try:
        with db.connect() as conn:
            return dict(summary.end_of_shift(conn, _local(as_of)))
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc


class Overview(BaseModel):
    """Everything the control-room page shows before anyone asks a question."""

    as_of: str
    summary: dict[str, Any]
    trips: list[tools.TripRisk]
    inbound: list[tools.InboundTruck]
    #: per truck id, the parcels waiting to be sorted up to and including its last one
    queue_ahead: dict[int, int]
    hourly: list[tools.HourPoint]
    first_departure: datetime | None
    heads: dict[str, int]
    board: tools.Board
    simulated: bool


@app.get("/api/hourly")
def hourly(as_of: datetime, hours: int = Query(12, ge=1, le=72)) -> list[tools.HourPoint]:
    """The charts' zoom and pan: the last `hours` hours up to `as_of`."""
    try:
        with db.connect() as conn:
            return tools.hourly_flow(conn, _local(as_of), hours=hours)
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc


def _in_own_connection(fn: Any, *args: Any, **kwargs: Any) -> Any:
    with db.connect() as conn:
        return fn(conn, *args, **kwargs)


@app.get("/api/overview")
def overview(as_of: datetime) -> Overview:
    at = _local(as_of)
    start, end = summary.shift_period(at)
    # the charts cover the chosen shift, from its first hour to `as_of`
    shift_hours = max(1, math.ceil((at - start) / timedelta(hours=1)))
    # each query reads the parcel table on its own; separate connections let them run side by side
    jobs = {
        "summary": (summary.end_of_shift, at),
        "trips": (tools.trips_at_risk, at, 3, 8),
        "inbound": (tools.inbound_trucks, at),
        "hourly": (tools.hourly_flow, at, shift_hours),
        "first": (tools.first_planned_departure, start),
        "heads": (tools.heads, at),
        "board": (tools.shift_board, at, start, end),
    }
    try:
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            done = {name: pool.submit(_in_own_connection, *job) for name, job in jobs.items()}
            got = {name: future.result() for name, future in done.items()}
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    try:
        ahead = _in_own_connection(tools.queue_ahead, at, [t["trip_id"] for t in got["trips"]])
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return Overview(
        as_of=at.isoformat(),
        summary=dict(got["summary"]),
        trips=got["trips"],
        inbound=got["inbound"],
        queue_ahead=ahead,
        hourly=got["hourly"],
        first_departure=got["first"],
        heads=got["heads"],
        board=got["board"],
        simulated=True,
    )


@app.get("/api/outbox")
def outbox_list() -> list[dict[str, Any]]:
    return outbox.recent()


# The page is the exported Next.js site in web/ (`make web`). It is mounted last so /api wins.
WEB_DIR = Path(os.environ.get("WEB_DIR", Path(__file__).resolve().parents[2] / "web" / "out"))
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
else:

    @app.get("/", response_class=HTMLResponse)
    def missing_page() -> HTMLResponse:
        note = "<p>ยังไม่ได้สร้างหน้าเว็บ รัน make web ก่อน (the page is not built, run make web)</p>"
        return HTMLResponse(note, status_code=503)
