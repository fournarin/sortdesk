"""HTTP API and the one page that uses it. Run with `make app`."""

import hmac
import logging
import math
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field, StrictBool

from . import db, limits, line, outbox, summary, tools
from .agent import BANGKOK, Floor, State, build_graph, lang_of
from .assistant import Model, ModelError, Number, gemini
from .planner import Move, after_moves

app = FastAPI(title="sortdesk")
log = logging.getLogger(__name__)


def _lookup(as_of: datetime, hours: int, limit: int) -> list[tools.TripRisk]:
    with db.connect() as conn:
        return tools.trips_by_risk(conn, as_of, hours=hours, limit=limit)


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
model = configured_model()
graph = build_graph(_lookup, _staffing, _queue, _checkpoints, model)
# answers from fixed queries when the model cannot be reached, e.g. the free quota is used up
plain_graph = build_graph(_lookup, _staffing, _queue, _checkpoints)
NO_MODEL_NOTE = {
    "th": "(โมเดลตอบไม่ได้ตอนนี้ จึงตอบจากคำสั่งค้นข้อมูลแบบตายตัว)",
    "en": "(The model can't answer right now, so this answer comes from a fixed query.)",
}
# only set on the public demo (see docs/deploy.md); unset, nothing is limited
model_limits = limits.ModelLimits.from_env()
LIMIT_NOTES = {
    "th": {
        "hour": "(เดโมนี้ให้ถามโมเดลได้ {n} ครั้งต่อชั่วโมง คำถามนี้จึงตอบจากคำสั่งค้นข้อมูลแบบตายตัว ถามโมเดลได้อีกในราว {m} นาที)",
        "day": "(วันนี้คำถามถึงโมเดลครบจำนวนที่เดโมตั้งไว้แล้ว คำถามนี้จึงตอบจากคำสั่งค้นข้อมูลแบบตายตัว)",
    },
    "en": {
        "hour": "(This demo lets each visitor ask the model {n} times an hour, "
        "so this answer comes from a fixed query. You can ask the model again in about {m} minutes.)",
        "day": "(The demo has used today's questions to the model, so this answer comes from a fixed query.)",
    },
}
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


def _prune_outbox_every(seconds: float) -> None:
    while True:
        try:
            outbox.prune()
        except psycopg.Error as exc:
            log.warning("could not prune the outbox: %s", exc)
        time.sleep(seconds)


if outbox.keep_minutes() is not None:
    threading.Thread(target=_prune_outbox_every, args=(300,), daemon=True, name="outbox-prune").start()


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


def _limit_note(visitor: str, lang: str) -> str | None:
    """The note to show when this question may not go to the model, else None."""
    if model is None:
        return None  # no model to protect; the fixed query answers anyway
    hit = model_limits.take(visitor)
    if hit is None:
        return None
    return LIMIT_NOTES[lang][hit].format(n=model_limits.per_hour, m=model_limits.wait_minutes(visitor))


def _run_ask(question_text: str, as_of: datetime, hours: int, visitor: str) -> tuple[dict[str, Any], str]:
    """Answer one question, from the model when the limits allow, else from the fixed query."""
    thread_id = uuid.uuid4().hex
    question: State = {"question": question_text, "as_of": _local(as_of).isoformat(), "hours": hours}
    lang = lang_of(question_text)
    note = _limit_note(visitor, lang)
    try:
        if note:
            state = plain_graph.invoke(question, _config(thread_id))
            state["answer"]["text"] = f"{state['answer']['text']}\n{note}"
        else:
            try:
                state = graph.invoke(question, _config(thread_id))
            except ModelError as exc:
                log.warning("model unavailable: %s", exc)
                thread_id = uuid.uuid4().hex
                state = plain_graph.invoke(question, _config(thread_id))
                state["answer"]["text"] = f"{state['answer']['text']}\n{NO_MODEL_NOTE[lang]}"
    except psycopg.Error as exc:  # e.g. data is being reloaded, or the 5 s limit
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return state, thread_id


@app.post("/api/ask")
def ask(req: AskRequest, request: Request) -> AskResponse:
    visitor = request.client.host if request.client else "unknown"
    state, thread_id = _run_ask(req.question, req.as_of, req.hours, visitor)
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
        "trips": (tools.trips_by_risk, at, 3, 8),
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


# The LINE chat. n8n checks LINE's signature and sends the replies (see integrations/n8n);
# these two endpoints only answer n8n, which sends the shared SORTDESK_BOT_TOKEN. Unset, they
# do not exist.
BOT_TOKEN = os.environ.get("SORTDESK_BOT_TOKEN", "").strip()
# the page the cards' button opens
BOARD_URL = os.environ.get("SORTDESK_PUBLIC_URL", "").strip() or None


def now() -> datetime:
    """The moment a LINE question is about.

    The demo's data is a few simulated days, so SORTDESK_DEMO_LOOP names a stretch of one of
    them, "start/end", and the clock plays that stretch over and over through the real day.
    Unset, it is the real time.
    """
    real = datetime.now(BANGKOK).replace(second=0, microsecond=0)
    loop = os.environ.get("SORTDESK_DEMO_LOOP", "").strip()
    if not loop:
        return real
    start, end = (_local(datetime.fromisoformat(part)) for part in loop.split("/"))
    length = max(1, int((end - start).total_seconds() // 60))
    minute = real.hour * 60 + real.minute
    return start + timedelta(minutes=minute % length)


def _bot(authorization: str | None) -> None:
    if not BOT_TOKEN:
        raise HTTPException(status_code=404)
    sent = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(sent.encode(), BOT_TOKEN.encode()):
        raise HTTPException(status_code=401, detail="wrong bot token")


class LineEvent(BaseModel):
    event: dict[str, Any]


class LineReply(BaseModel):
    messages: list[dict[str, Any]]


class LineAlerts(BaseModel):
    as_of: str
    trip_ids: list[int]
    messages: list[dict[str, Any]]


def _alerts(as_of: datetime, skip: set[int], lang: str) -> tuple[list[tools.TripRisk], line.Message | None]:
    try:
        trips = [t for t in line.at_risk(_lookup(as_of, hours=3, limit=20)) if t["trip_id"] not in skip]
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return trips, (line.alert_message(trips, as_of, BOARD_URL, lang) if trips else None)


@app.post("/api/line/event")
def line_event(req: LineEvent, authorization: str | None = Header(default=None)) -> LineReply:
    """The reply to one LINE webhook event. Each LINE user has the same model limits as a visitor."""
    _bot(authorization)
    at = now()

    def ask_one(question: str, who: str) -> dict[str, Any]:
        state, _ = _run_ask(question, at, 3, who)
        return dict(state["answer"])

    return LineReply(
        messages=line.messages_for(req.event, ask_one, lambda lang: _alerts(at, set(), lang)[1], BOARD_URL)
    )


@app.get("/api/line/alerts")
def line_alerts(
    skip: str = Query("", description="trip ids already sent, comma separated"),
    lang: str = Query("th", pattern="^(th|en)$"),
    authorization: str | None = Header(default=None),
) -> LineAlerts:
    """The push message for trucks that newly look late, or no message when there are none."""
    _bot(authorization)
    try:
        skipped = {int(x) for x in skip.split(",") if x.strip()}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="skip takes trip ids, e.g. 12,40") from exc
    at = now()
    trips, card = _alerts(at, skipped, lang)
    return LineAlerts(as_of=at.isoformat(), trip_ids=[t["trip_id"] for t in trips], messages=[card] if card else [])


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
