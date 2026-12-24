"""HTTP API and the one page that uses it. Run with `make app`."""

import hmac
import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, StrictBool, StringConstraints
from typing_extensions import TypedDict

from . import (
    accounts,
    answers,
    causes,
    clock,
    db,
    desk,
    guard,
    handover,
    limits,
    line,
    line_menu,
    line_push,
    line_webhook,
    notes,
    orders,
    outbox,
    outcome,
    question,
    summary,
    tools,
)
from .agent import ROLE_TH, Answer, Floor, Said, State, build_graph, lang_of, list_moves
from .assistant import Model, ModelError, Number, QuotaExhausted, gemini
from .planner import ROLES, Move, Outlook, Step, advise, after_moves, can_sort, hours_at, wait_now

app = FastAPI(title="sortdesk")
# the overview is a few hundred KB of JSON; compressed it is a small part of that
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
log = logging.getLogger(__name__)
request_limit = limits.RequestLimit.from_env()


@app.middleware("http")
async def limit_requests(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """The page's own files and the platform's health check are free; LINE calls from few addresses."""
    path = request.url.path
    if path.startswith("/api/") and not path.startswith(("/api/health", "/api/line/")):
        if not request_limit.allows(limits.visitor_of(request)):
            detail = "เรียกถี่เกินไป รอสักครู่แล้วลองใหม่"
            return JSONResponse({"detail": detail}, status_code=429, headers={"Retry-After": "60"})
    return await call_next(request)


# what a page needs before anyone has signed in; LINE and n8n bring their own proof
OPEN_PATHS = ("/api/health", "/api/line/", "/api/me", "/api/login", "/api/logout")


@app.middleware("http")
async def members_first(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """With SORTDESK_ACCESS=members the API answers only someone who is signed in."""
    path = request.url.path
    if accounts.members_only() and path.startswith("/api/") and not path.startswith(OPEN_PATHS):
        try:
            who = await run_in_threadpool(_who, request)
        except psycopg.Error as exc:
            return JSONResponse({"detail": f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}"}, status_code=503)
        if who is None:
            return JSONResponse({"detail": "ต้องเข้าสู่ระบบก่อน"}, status_code=401)
    return await call_next(request)


@app.exception_handler(psycopg.Error)
def database_trouble(_: Request, exc: psycopg.Error) -> JSONResponse:
    log.warning("the database did not answer: %s", exc)
    return JSONResponse({"detail": f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}"}, status_code=503)


@app.exception_handler(RequestValidationError)
def not_understood(_: Request, exc: RequestValidationError) -> JSONResponse:
    """What is wrong and where, without sending back what was typed: it may be a password."""
    return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]}, status_code=422)


# added last, so they are the outermost: also a refusal carries the headers
app.add_middleware(guard.BodyLimit)
app.add_middleware(guard.Headers)


def _who(request: Request) -> accounts.Account | None:
    return accounts.signed_in(request.cookies.get(accounts.COOKIE))


def _lookup(as_of: datetime, hours: int, limit: int) -> list[tools.TripRisk]:
    with db.connect(as_of) as conn:
        trips = tools.trips_by_risk(conn, as_of, hours=hours, limit=limit)
        # a full truck whose parcels are all sorted has nothing else to explain
        behind = [t for t in trips if t.get("on_time") in ("late", "stopped", "tight") or _late_and_full(t)]
        moves = [m for confirmed in tools.confirmed_moves(conn, as_of) for m in confirmed]
        found = causes.causes_for(conn, as_of, [t["trip_id"] for t in behind], after_moves({}, moves))
    for trip in behind:
        trip["causes"] = found[trip["trip_id"]]
    for trip in trips:
        if trip.get("on_time") == "full":
            full = causes.truck_full(trip["capacity"], trip["left_behind"])
            trip["causes"] = [full, *trip.get("causes", [])]
    return trips


def _late_and_full(trip: tools.TripRisk) -> bool:
    by = trip.get("sorted_by")
    return trip.get("on_time") == "full" and trip["waiting_sort"] > 0 and (by is None or by > trip["cutoff"])


def _heads(conn: psycopg.Connection[Any], as_of: datetime) -> tuple[dict[str, int], list[list[Move]]]:
    """People per role with the confirmed moves applied, and those moves, one list per confirmation."""
    counted = tools.confirmed_moves(conn, as_of)
    return after_moves(tools.heads(conn, as_of), [m for moves in counted for m in moves]), counted


def _staffing(as_of: datetime) -> Floor:
    with db.connect(as_of) as conn:
        queues = tools.queues(conn, as_of)
        heads, counted = _heads(conn, as_of)
        to_sort = tools.waiting(conn, as_of)["to_sort"]
        own_data = tools.own_data(conn)
        stop = tools.sorter_stop(conn, as_of)
    confirmed = [m for moves in counted for m in moves]
    return {
        "queues": queues,
        "heads": heads,
        "confirmed": confirmed,
        "seen": len(counted),
        "to_sort": to_sort,
        "own_data": own_data,
        "stopped_since": stop["start"] if stop and stop["ended"] is None else None,
    }


def _outlook(as_of: datetime) -> Outlook:
    with db.connect(as_of) as conn:
        return tools.outlook(conn, as_of)


class TooOld(Exception):
    """The plan is for a moment that has passed while the clock runs."""


class Confirmed(TypedDict, total=False):
    by: str | None
    given: outbox.Given | outbox.Cancelled | None
    along: int


#: who is confirming in this request, and what; empty for a database without accounts
_confirmed: ContextVar[Confirmed] = ContextVar("confirmed", default={})  # noqa: B039


def _given(answer: dict[str, Any]) -> outbox.Given | None:
    """The order or the plan in a confirmed answer, as the page would keep it. A message about a truck is neither."""
    if "trip_id" not in answer and "heads" not in answer:
        return None
    at = answer["as_of"]
    if "trip_id" in answer:
        return {"order": {k: answer[k] for k in ("kind", "trip_id", "minutes")} | {"at": at}, "moves": None}
    return {"order": None, "moves": {k: answer[k] for k in ("moves", "heads", "queues")} | {"at": at}}


def _queue(thread_id: str, message: str, effect: outbox.Effect | None) -> int:
    if effect and clock.too_old_to_decide(datetime.fromisoformat(effect["since"])):
        raise TooOld
    outbox_id = outbox.add(thread_id, message, effect, **_confirmed.get())
    _overviews.clear()  # the heads in them do not count this move
    for kept in _handovers.values():
        kept.clear()
    to_prune.set()
    return outbox_id


def configured_model() -> tuple[str, Model] | None:
    """The model named in .env, or None to answer from fixed queries only."""
    key, name = os.environ.get("GEMINI_API_KEY"), os.environ.get("SORTDESK_MODEL")
    return (name, gemini(key, name)) if key and name else None


# TODO: paused approvals live in memory, so a restart forgets them. Use a Postgres
# checkpointer when that matters.
_checkpoints = InMemorySaver()
model = configured_model()


@lru_cache(maxsize=1)
def _hubs() -> tuple[question.Hub, ...]:
    """Every destination of this center. It changes only when other data is loaded, with a restart."""
    with db.connect() as conn:
        rows = conn.execute("select distinct hub_th, hub_en from kpi.truck order by hub_en").fetchall()
    return tuple(question.Hub(r["hub_th"], r["hub_en"]) for r in rows)


def _rounds(at: datetime, hubs: Sequence[question.Hub], since: datetime, until: datetime) -> list[answers.Round]:
    with db.connect(at) as conn:
        return answers.rounds(conn, at, hubs, since, until)


# read through this module when they are called, so that a test can put its own floor in their place
desk_reader = answers.Desk(
    trips=lambda at, hours, limit: _lookup(at, hours, limit),
    floor=lambda at: _staffing(at),
    outlook=lambda at: _outlook(at),
    rounds=lambda at, hubs, since, until: _rounds(at, hubs, since, until),
    connect=lambda at: db.connect(at),
    hubs=lambda: _hubs(),
)


def _fixed(state: State) -> tuple[Answer, str | None]:
    return answers.reply(state, desk_reader)


graph = build_graph(_lookup, _staffing, _queue, _checkpoints, model, _outlook, _fixed)
# answers from fixed queries when the model cannot be reached, e.g. the free quota is used up
plain_graph = build_graph(_lookup, _staffing, _queue, _checkpoints, outlook=_outlook, fixed=_fixed)
NO_MODEL_NOTE = {
    "th": "(ตอนนี้ AI ยังตอบไม่ได้ คำตอบนี้จึงดึงจากข้อมูลในศูนย์โดยตรง ลองถามใหม่ในอีกสักครู่)",
    "en": "(The AI can't answer right now, so this comes straight from the floor's data. Try again in a moment.)",
}
# the day's free questions are used up: Google's own quota, or the demo's cap below
USED_UP_NOTE = {
    "th": "(โควตา AI ฟรีของวันนี้หมดแล้ว คำตอบนี้จึงดึงจากข้อมูลในศูนย์โดยตรง ถาม AI ได้อีก{when} "
    "ระหว่างนี้ปุ่มเมนูกับบอร์ดใช้ได้ตามปกติ)",
    "en": "(Today's free AI quota is used up, so this comes straight from the floor's data. The AI is back {when}. "
    "The menu buttons and the board work as usual.)",
}
# only set on the public demo (see docs/deploy.md); unset, nothing is limited
model_limits = limits.ModelLimits.from_env()
HOUR_NOTE = {
    "th": "(เดโมนี้ให้ถาม AI ได้คนละ {n} ครั้งต่อชั่วโมง คำตอบนี้จึงดึงจากข้อมูลในศูนย์โดยตรง ถาม AI ได้อีกในราว {m} นาที "
    "ระหว่างนี้ปุ่มเมนูกับบอร์ดใช้ได้ตามปกติ)",
    "en": "(This demo lets each visitor ask the AI {n} times an hour, so this comes straight from the floor's data. "
    "You can ask the AI again in about {m} minutes. The menu buttons and the board work as usual.)",
}
_approval_lock = threading.Lock()
MAX_WAITING = 300
_waiting: deque[str] = deque()  # threads paused for the lead, oldest first


def _keep(thread_id: str, waits: bool) -> None:
    """Keep an answer's state only while it waits for the lead. The checkpointer never forgets on its own,
    at some 30 KB an answer, and suggestions nobody decides on would pile up, so the oldest make room."""
    if not waits:
        _checkpoints.delete_thread(thread_id)
        return
    with _approval_lock:
        _waiting.append(thread_id)
        while len(_waiting) > MAX_WAITING:
            _checkpoints.delete_thread(_waiting.popleft())


def _forget(thread_id: str) -> None:
    """Drop a decided answer; the caller holds _approval_lock."""
    _checkpoints.delete_thread(thread_id)
    if thread_id in _waiting:
        _waiting.remove(thread_id)


def _in_range(ts: datetime) -> datetime:
    # nearer the ends of the calendar the time zone and the look-back windows overflow
    if not 2000 <= ts.year <= 2100:
        raise ValueError("the year must be between 2000 and 2100")
    return ts


def _valid_text(value: Any) -> Any:
    """Half a surrogate pair (a cut emoji) and NUL are legal in JSON but cannot be stored or sent on."""
    if not isinstance(value, str):
        return value
    return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace").replace("\0", "")


def _plain(value: Any) -> Any:
    """The same for a name or a password, where a quietly changed one would be worse than a refused one."""
    if isinstance(value, str) and ("\0" in value or any("\ud800" <= c <= "\udfff" for c in value)):
        raise ValueError("a character that cannot be stored")
    return value


def _small(value: Any) -> Any:
    return value.strip().lower() if isinstance(value, str) else value


AsOf = Annotated[datetime, AfterValidator(_in_range)]


Text = Annotated[str, BeforeValidator(_valid_text)]


class Turn(BaseModel):
    question: Text = Field(max_length=500)
    answer: Text = Field(max_length=1500)


class AskRequest(BaseModel):
    question: Text = Field(min_length=1, max_length=500)
    as_of: AsOf = Field(description="Bangkok time if no offset is given")
    hours: int = Field(default=3, ge=1, le=12)
    history: list[Turn] = Field(default=[], max_length=4, description="what was said before, oldest first")


class AskResponse(BaseModel):
    question: str
    as_of: str
    text: str
    trips: list[tools.TripRisk]
    source: str
    model: str | None
    kind: str
    numbers: list[Number]
    causes: list[str]
    simulated: bool
    thread_id: str
    draft: str | None  # waiting for approval when not null


Lang = Literal["th", "en"]


class MovesRequest(BaseModel):
    as_of: AsOf = Field(description="Bangkok time if no offset is given")
    lang: Lang = "th"


class MovesResponse(BaseModel):
    as_of: str
    text: str
    moves: list[Move]
    queues: dict[str, int]
    heads: dict[str, int]
    steps: list[Step]
    missed_before: int
    missed_after: int
    until: str | None
    source: str
    model: str | None
    simulated: bool
    thread_id: str
    draft: str | None


class OrderGiven(BaseModel):
    kind: orders.OrderKind
    trip_id: int
    minutes: int = Field(default=0, ge=0, le=60)
    at: AsOf


class MovesGiven(BaseModel):
    moves: list[Move] = Field(max_length=12)
    heads: dict[str, int]
    queues: dict[str, int]
    at: AsOf


MOST_ORDERS, MOST_MOVES = 40, 10


class OrdersGiven(BaseModel):
    orders: list[OrderGiven] = Field(default=[], max_length=MOST_ORDERS)
    moves: list[MovesGiven] = Field(default=[], max_length=MOST_MOVES)


class OrderRequest(BaseModel):
    kind: orders.OrderKind
    trip_id: int
    as_of: AsOf = Field(description="Bangkok time if no offset is given")
    minutes: int = Field(default=20, ge=5, le=60, description="how long to hold the truck")
    lang: Lang = "th"
    given: OrdersGiven = Field(default=OrdersGiven(), description="what is confirmed already, on the open demo")


class OrderResponse(BaseModel):
    order: orders.Order
    simulated: bool
    thread_id: str
    draft: str


class Seen(BaseModel):
    """What the lead had on screen, so that a restarted server can work the same thing out again."""

    draft: Text = Field(max_length=2000)
    as_of: AsOf
    lang: Lang = "th"
    order: OrderRequest | None = None  # none: a staffing plan


class Decision(BaseModel):
    approve: StrictBool
    seen: Seen | None = None
    given: OrdersGiven = OrdersGiven()  # as in OrderRequest, so that one order is not given twice


class DecisionResponse(BaseModel):
    status: str  # approved, rejected
    outbox_id: int | None = None


to_prune = threading.Event()  # set while a confirmed message may be left
to_prune.set()


def _prune_outbox_every(seconds: float) -> None:
    """Only while there is something to remove: asking all day would keep a free database awake."""
    while True:
        to_prune.wait()
        to_prune.clear()  # before looking, so that a message added meanwhile sets it again
        try:
            outbox.prune()
            if outbox.confirmed_left():
                to_prune.set()
        except psycopg.Error as exc:
            log.warning("could not prune the outbox: %s", exc)
            to_prune.set()
        time.sleep(seconds)


if outbox.keep_minutes() is not None:
    threading.Thread(target=_prune_outbox_every, args=(300,), daemon=True, name="outbox-prune").start()


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}


HEALTH_FOR = 3600  # seconds
_healthy: dict[str, Any] = {}


@app.get("/api/health")
def health() -> dict[str, Any]:
    """Whether the app and its database are up.

    The host asks every few seconds. A good answer is given again for an hour, so that this alone does not
    keep a database awake that is paid for, or limited, by the hour.
    """
    asked = time.monotonic()
    if _healthy and asked - _healthy["at"] < HEALTH_FOR:
        return dict(_healthy["said"])
    try:
        with db.connect() as conn:
            reading = clock.reading(*tools.data_range(conn))
    except Exception as exc:  # the page shows this instead of a blank screen
        raise HTTPException(status_code=503, detail=f"database not ready: {type(exc).__name__}") from exc
    said = {"first_cutoff": reading["first"], "last_cutoff": reading["last"], "simulated": True}
    _healthy.update(at=asked, said=said)
    return said


@app.get("/api/clock")
def clock_now() -> clock.Clock:
    """What time it is on the floor, and how far back the page may look."""
    if clock.live():
        now = clock.now()
        return clock.reading(now, now)  # the range follows the clock, so the database is not asked
    try:
        with db.connect() as conn:
            return clock.reading(*tools.data_range(conn))
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"database not ready: {type(exc).__name__}") from exc


def _limit_note(visitor: str, lang: str) -> str | None:
    """The note to show when this question may not go to the model, else None."""
    if model is None:
        return None  # no model to protect; the fixed query answers anyway
    hit = model_limits.take(visitor)
    if hit is None:
        return None
    if hit == "day":
        return _used_up(limits.next_day(clock.BANGKOK), lang)
    return HOUR_NOTE[lang].format(n=model_limits.per_hour, m=model_limits.wait_minutes(visitor))


def _used_up(back: datetime, lang: str) -> str:
    """The note for a day's quota that is used up, with when it starts again, in Bangkok time."""
    at = back.astimezone(clock.BANGKOK)
    today = at.date() == datetime.now(clock.BANGKOK).date()
    if (at.hour, at.minute) == (0, 0):
        when = "after midnight, Bangkok time" if lang == "en" else "หลังเที่ยงคืน"
    elif lang == "en":
        when = f"{'today' if today else 'tomorrow'} at about {at:%H:%M} Bangkok time"
    else:
        when = f"{'วันนี้' if today else 'พรุ่งนี้'}ราว {at:%H:%M} น."
    return USED_UP_NOTE[lang].format(when=when)


def _run_ask(
    question_text: str, as_of: datetime, hours: int, visitor: str, history: list[Said] | None = None
) -> tuple[dict[str, Any], str]:
    """Answer one question: from the desk's own figures where they answer it for sure (answers.for_model), from
    the model otherwise, and from the figures again when the model cannot be asked."""
    thread_id = uuid.uuid4().hex
    at = clock.moment(as_of)
    asked: State = {"question": question_text, "as_of": at.isoformat(), "hours": hours}
    if history:
        asked["history"] = history
    lang = lang_of(question_text)
    try:
        read = question.read(question_text, _hubs(), history or [])  # type: ignore[arg-type]
        about = answers.for_model(read, at, hours, desk_reader)
        note = None if about is None else _limit_note(visitor, lang)
        if about:
            asked["about"] = about
        if about is None:
            state = plain_graph.invoke(asked, _config(thread_id))
        elif note:
            state = plain_graph.invoke(asked, _config(thread_id))
            state["answer"]["text"] = f"{state['answer']['text']}\n{note}"
        else:
            try:
                state = graph.invoke(asked, _config(thread_id))
            except ModelError as exc:
                log.warning("model unavailable: %s", exc)
                _keep(thread_id, waits=False)
                thread_id = uuid.uuid4().hex
                state = plain_graph.invoke(asked, _config(thread_id))
                used_up = isinstance(exc, QuotaExhausted)
                note = _used_up(limits.next_day(limits.GEMINI_DAY), lang) if used_up else NO_MODEL_NOTE[lang]
                state["answer"]["text"] = f"{state['answer']['text']}\n{note}"
    except psycopg.Error as exc:  # e.g. data is being reloaded, or the 5 s limit
        _keep(thread_id, waits=False)
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    _keep(thread_id, waits=bool(state.get("draft")))
    return state, thread_id


@app.post("/api/ask")
def ask(req: AskRequest, request: Request) -> AskResponse:
    said: list[Said] = [{"question": t.question, "answer": t.answer} for t in req.history]
    state, thread_id = _run_ask(req.question, req.as_of, req.hours, limits.visitor_of(request), said)
    return AskResponse(**state["answer"], simulated=True, thread_id=thread_id, draft=state.get("draft"))


def _signs() -> bool:
    """Whether an order can be kept with who gave it. Without that it is still confirmed, only unsigned."""
    return accounts.ready() and outbox.has_names()


def _shared() -> bool:
    """Whether the orders counted are everyone's, from the outbox, and not the ones the page sends."""
    return accounts.members_only() and _signs()


def _in_force(given: OrdersGiven) -> list[outcome.Ordered]:
    ordered: dict[tuple[int, str], outcome.Ordered] = {}
    for o in given.orders:  # the last word counts: a truck is held once, for the length asked for last
        ordered[o.trip_id, o.kind] = {
            "kind": o.kind,
            "trip_id": o.trip_id,
            "minutes": o.minutes,
            "at": clock.moment(o.at),
        }
    return list(ordered.values())


def _counted(at: datetime, sent: OrdersGiven) -> tuple[list[outcome.Ordered], list[outcome.Moved]]:
    """The confirmed orders and moves an estimate at `at` counts; `sent` are those the page kept."""
    given = _everyones(at) if _shared() else sent
    return _in_force(given), _moved(given.moves)


def _moved(moves: list[MovesGiven]) -> list[outcome.Moved]:
    return [{"moves": m.moves, "heads": m.heads, "queues": m.queues, "at": clock.moment(m.at)} for m in moves]


class Refused(Exception):
    """An order that somebody confirmed first. The page words it from `code` and `at`; `detail` is for the rest."""

    def __init__(self, code: Literal["given", "moved"], at: datetime, detail: str) -> None:
        self.code, self.at = code, at.astimezone(clock.BANGKOK)
        self.detail = detail.format(at=f"{self.at:%H:%M}")


def _not_twice(req: OrderRequest | OrderGiven, ordered: list[outcome.Ordered]) -> None:
    for o in ordered:
        if (o["trip_id"], o["kind"]) == (req.trip_id, req.kind) and (req.kind != "hold" or o["minutes"] == req.minutes):
            raise Refused("given", o["at"], "สั่งไปแล้วเมื่อ {at}")


@app.exception_handler(Refused)
def refused(_: Request, exc: Refused) -> JSONResponse:
    return JSONResponse({"detail": exc.detail, "code": exc.code, "at": exc.at.isoformat()}, status_code=409)


def _suggest(thread_id: str, as_of: datetime, lang: str, order: OrderRequest | None = None) -> dict[str, Any]:
    """Work out a staffing plan, or an order for one truck, up to where it waits for the lead."""
    at = clock.moment(as_of)
    start: State = {"kind": "order" if order else "moves", "as_of": at.isoformat(), "lang": lang}
    if order:
        with db.connect(at) as conn:
            given = _counted(at, order.given)
            start["order"] = orders.facts(conn, at, order.trip_id, order.kind, order.minutes, lang, *given)
    return dict(graph.invoke(start, _config(thread_id)))


class OutcomeRequest(OrdersGiven):
    as_of: AsOf
    #: a staffing plan nobody has confirmed, counted as if it were: what it brings, by the desk's own estimate
    plan: MovesGiven | None = None


@app.post("/api/trucks/{trip_id}/orders")
def truck_orders(trip_id: int, req: OutcomeRequest) -> list[orders.Choice]:
    """What the lead could still order for this truck and what each should bring on top of what is confirmed,
    without a draft to confirm."""
    at = clock.moment(req.as_of)
    try:
        with db.connect(at) as conn:
            return orders.choices(conn, at, trip_id, *_counted(at, req))
    except orders.NoTruck as exc:
        raise HTTPException(status_code=404, detail="รถคันนี้ตัดรอบไปแล้ว") from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc


@app.post("/api/orders")
def order_for_truck(req: OrderRequest) -> OrderResponse:
    """What sorting one truck first, holding it or an extra truck should bring, with the message to confirm."""
    _not_twice(req, _counted(clock.moment(req.as_of), req.given)[0])
    thread_id = uuid.uuid4().hex
    try:
        state = _suggest(thread_id, req.as_of, req.lang, req)
    except orders.NoTruck as exc:
        raise HTTPException(status_code=404, detail="รถคันนี้ตัดรอบไปแล้ว") from exc
    except psycopg.Error as exc:
        _keep(thread_id, waits=False)
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    _keep(thread_id, waits=True)
    return OrderResponse(order=state["answer"], simulated=True, thread_id=thread_id, draft=state["draft"])


@app.post("/api/moves")
def moves(req: MovesRequest) -> MovesResponse:
    thread_id = uuid.uuid4().hex
    try:
        state = _suggest(thread_id, req.as_of, req.lang)
    except psycopg.Error as exc:
        _keep(thread_id, waits=False)
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    _keep(thread_id, waits=bool(state.get("draft")))
    return MovesResponse(**state["answer"], simulated=True, thread_id=thread_id, draft=state.get("draft"))


class OutcomeResponse(BaseModel):
    trucks: list[outcome.After]
    boosts: list[outcome.Boost]
    #: the orders it counts, where everyone at the hub shares them; otherwise the page sent them
    given: OrdersGiven | None = None


@app.post("/api/outcome")
def what_orders_do(req: OutcomeRequest) -> OutcomeResponse:
    """How the trucks should stand at `as_of` after the orders confirmed: an estimate, not a record.

    On the open demo those are the visitor's own, sent by the page, so that visitors do not order each other's
    trucks about. Where members sign in they are everyone's, from the outbox."""
    at = clock.moment(req.as_of)
    ordered, moved = _counted(at, req)
    if req.plan:
        moved += _moved([req.plan])
    with db.connect(at) as conn:
        got = outcome.estimate(conn, at, ordered, moved)
    return OutcomeResponse(**got, given=_everyones(at) if _shared() else None)


def _everyones(at: datetime) -> OrdersGiven:
    ordered: dict[tuple[int, str], dict[str, Any]] = {}
    moved = []
    for row in outbox.given(at):
        order, moves = row["given"]["order"], row["given"]["moves"]
        if order:
            # calling off a hold ends it, also when it had taken the place of a shorter one
            ordered.pop((order["trip_id"], order["kind"]), None)
            if not row["cancelled"]:
                ordered[order["trip_id"], order["kind"]] = order
        elif moves and not row["cancelled"]:
            moved.append(moves)
    return OrdersGiven.model_validate(
        {"orders": list(ordered.values())[-MOST_ORDERS:], "moves": moved[-MOST_MOVES:]}
    )


def _waits(thread_id: str) -> bool:
    return graph.get_state(_config(thread_id)).next == ("approval",)


def _again(thread_id: str, seen: Seen) -> bool:
    """Bring back a suggestion the server forgot (it restarted, or it is a very old one). It only waits for
    the lead again when it comes out word for word as the lead saw it."""
    try:
        state = _suggest(thread_id, seen.as_of, seen.lang, seen.order)
    except (psycopg.Error, orders.NoTruck):
        return False
    if state.get("draft") == seen.draft and _waits(thread_id):
        return True
    _forget(thread_id)
    return False


@app.post("/api/approvals/{thread_id}")
def decide(thread_id: str, decision: Decision, request: Request) -> DecisionResponse:
    """The lead's confirm or cancel for one paused answer. Each pause is decided once."""
    signs = decision.approve and _signs()
    who = _who(request) if signs else None
    with _approval_lock:
        if not _waits(thread_id) and not (decision.approve and decision.seen and _again(thread_id, decision.seen)):
            raise HTTPException(status_code=404, detail="ไม่มีรายการที่รอยืนยัน")
        asked = graph.get_state(_config(thread_id)).values
        try:
            if (
                decision.approve
                and "order" in asked
                and clock.too_old_to_decide(datetime.fromisoformat(asked["as_of"]))
            ):
                raise TooOld
            if decision.approve and "order" in asked:
                judged = clock.moment(now()) if clock.live() else datetime.fromisoformat(asked["as_of"])
                given, _ = _counted(judged, decision.given)
                order = {k: asked["answer"][k] for k in ("kind", "trip_id", "minutes")}
                _not_twice(OrderGiven(**order, at=judged), given)
            if signs:
                _confirmed.set({"by": who["name"] if who else None, "given": _given(asked["answer"])})
            state = graph.invoke(Command(resume=decision.approve), _config(thread_id))
        except outbox.Stale as exc:
            if exc.at:
                raise Refused("moved", exc.at, "มีคนยืนยันย้ายคนไปแล้วเมื่อ {at} กดเสนอใหม่เพื่อดูแผนล่าสุด") from exc
            raise HTTPException(status_code=409, detail="คนในกะเปลี่ยนไปหลังคำแนะนำนี้ กดเสนอใหม่") from exc
        except TooOld as exc:
            detail = "คำแนะนำนี้เป็นของเวลาที่ผ่านไปแล้ว กลับมาที่เวลาตอนนี้แล้วกดเสนอใหม่"
            raise HTTPException(status_code=409, detail=detail) from exc
        except Refused:
            raise
        except Exception as exc:
            log.exception("a confirmed order was not saved")
            raise HTTPException(status_code=503, detail="ยังไม่ได้บันทึกคำสั่ง กดยืนยันอีกครั้ง") from exc
        finally:
            _forget(thread_id)
    if not decision.approve:
        return DecisionResponse(status="rejected")
    return DecisionResponse(status="approved", outbox_id=state["outbox_id"])


class CancelRequest(BaseModel):
    """Which confirmed order to call off. The open demo's outbox does not say what an order was, so the page does."""

    outbox_id: int
    as_of: AsOf
    lang: Lang = "th"
    order: OrderGiven | None = None
    moves: MovesGiven | None = None
    confirm: StrictBool = False  # without it nothing is queued: the lead reads the message first


class CancelResponse(BaseModel):
    text: str
    at: str
    outbox_id: int | None = None  # of the message that calls it off


@app.post("/api/orders/cancel")
def cancel_order(req: CancelRequest, request: Request) -> CancelResponse:
    """Call off a confirmed order: a message to the team, and for people moved the same move back."""
    at = clock.moment(req.as_of)
    row = outbox.one(req.outbox_id)
    order, moves = req.order, req.moves
    if _shared():
        kept = (row or {}).get("given") or {}
        order = OrderGiven(**kept["order"]) if kept.get("order") else None
        moves = MovesGiven(**kept["moves"]) if kept.get("moves") else None
    if order is None and moves is None:
        raise HTTPException(status_code=404, detail="ไม่พบคำสั่งนี้แล้ว")
    back: list[Move] = []
    if order:
        try:
            with db.connect(at) as conn:
                text = orders.cancel_text(conn, at, order.trip_id, order.kind, order.minutes, order.at, req.lang)
        except orders.NoTruck as exc:
            raise HTTPException(status_code=404, detail="ไม่พบคำสั่งนี้แล้ว") from exc
    else:
        assert moves is not None
        back = moves_back(moves.moves)
        text = cancel_moves_text(at, clock.moment(moves.at), back, req.lang)
    if not req.confirm:
        return CancelResponse(text=text, at=at.isoformat())
    if clock.too_old_to_decide(at):
        raise HTTPException(status_code=409, detail="กำลังย้อนดูอยู่ กลับมาที่เวลาตอนนี้แล้วยกเลิกอีกครั้ง")
    effect: outbox.Effect | None = None
    if back and row and row["moves"] and row["moves_until"] > at and not row["cancelled_at"]:
        if min(after_moves(_staffing(at)["heads"], back).values()) < 0:
            raise HTTPException(status_code=409, detail="คนชุดนี้ถูกย้ายต่อไปจุดอื่นแล้ว ดูแผนย้ายคนใหม่แทน")
        effect = {"moves": back, "since": at.isoformat(), "until": row["moves_until"].isoformat(), "seen": None}
    kept_as: Confirmed = {"along": req.outbox_id}
    if _signs():
        who = _who(request)
        kept_as |= {
            "by": who["name"] if who else None,
            "given": {"order": None, "moves": None, "at": at.isoformat()},
        }
    _confirmed.set(kept_as)
    try:
        queued = _queue(f"{outbox.CANCEL}{req.outbox_id}", text, effect)
    except TooOld as exc:
        raise HTTPException(status_code=409, detail="กำลังย้อนดูอยู่ กลับมาที่เวลาตอนนี้แล้วยกเลิกอีกครั้ง") from exc
    except Exception as exc:
        log.exception("a cancelled order was not saved")
        raise HTTPException(status_code=503, detail="ยังไม่ได้ยกเลิก กดอีกครั้ง") from exc
    return CancelResponse(text=text, at=at.isoformat(), outbox_id=queued)


def moves_back(moves: list[Move]) -> list[Move]:
    return [
        {**m, "from_role": m["to_role"], "to_role": m["from_role"], "hours_before": None, "hours_after": 0}
        for m in moves
    ]


def cancel_moves_text(at: datetime, ordered: datetime, back: list[Move], lang: str) -> str:
    when, then = (f"{x.astimezone(clock.BANGKOK):%H:%M}" for x in (at, ordered))
    if lang == "en":
        return f"At {when} the move ordered at {then} is off, please go back: {list_moves(back, lang)}"
    people = " และ".join(f"จาก{ROLE_TH[m['from_role']]} {m['people']} คนกลับไป{ROLE_TH[m['to_role']]}" for m in back)
    return f"ณ {when} ขอยกเลิกการย้ายคนที่สั่งไว้ตอน {then} ให้คน{people}"


@app.get("/api/summary")
def shift_summary(as_of: AsOf, lang: Lang = "th") -> dict[str, Any]:
    """The end-of-shift summary at `as_of`. Reading only, nothing is sent."""
    at = clock.moment(as_of)
    try:
        with db.connect(at) as conn:
            return dict(summary.end_of_shift(conn, at, lang))
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc


@app.get("/api/handover")
def shift_handover(as_of: AsOf, lang: Lang = "th") -> dict[str, Any]:
    """The shift at `as_of` for the lead who takes over: figures, trucks and the floor as it is left."""
    at = clock.moment(as_of)

    def read(at: datetime) -> dict[str, Any]:
        with db.connect(at) as conn:
            return dict(handover.read(conn, at, lang))

    try:
        got = _handovers[lang].get(at, read) if clock.live() else read(at)
        # not kept with the rest: an order can come or go at any time
        return {**got, "orders": outbox.during(got["summary"]["shift_start"], got["summary"]["as_of"])}
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc


class Overview(BaseModel):
    """Everything the control-room page shows before anyone asks a question."""

    as_of: str
    clock: clock.Clock
    summary: dict[str, Any]
    trips: list[tools.TripRisk]
    loading: list[desk.LoadingTruck]
    inbound: list[tools.InboundTruck]
    at_doors: desk.AtDoors
    heads: dict[str, int]
    board: tools.Board
    last_scan: datetime | None = None  # only where scans arrive as they happen
    simulated: bool


def _in_own_connection(fn: Any, at: datetime, *args: Any) -> Any:
    with db.connect(at) as conn:
        return fn(conn, at, *args)


class _Overviews:
    """The overviews of the last few minutes. While the clock runs everyone looks at the same minute, so one
    page's read serves them all; a second page asking for the same minute waits for the first one's read."""

    KEEP = 12
    FOR = 90.0  # seconds: confirmed messages are also removed after a while, without passing through here

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._read: dict[datetime, tuple[float, Future[dict[str, Any]]]] = {}

    def get(self, at: datetime, read: Callable[[datetime], dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            since, future = self._read.get(at, (0.0, None))
            mine = future is None or time.monotonic() - since > self.FOR
            if mine:
                future = Future()
                self._read.pop(at, None)
                self._read[at] = (time.monotonic(), future)
                while len(self._read) > self.KEEP:
                    del self._read[next(iter(self._read))]
        assert future is not None
        if mine:
            try:
                future.set_result(read(at))
            except BaseException as exc:
                future.set_exception(exc)
                with self._lock:
                    if self._read.get(at, (0.0, None))[1] is future:
                        del self._read[at]
        return future.result()

    def clear(self) -> None:
        with self._lock:
            self._read.clear()


_overviews = _Overviews()
_handovers = {"th": _Overviews(), "en": _Overviews()}  # by language: a handover has sentences in it


def _read_overview(at: datetime) -> dict[str, Any]:
    start, end = summary.shift_period(at)
    # each query reads the parcel table on its own; separate connections let them run side by side
    jobs: dict[str, tuple[Any, ...]] = {
        "range": (lambda conn, _: tools.data_range(conn), at),
        "summary": (summary.end_of_shift, at),
        "trips": (tools.trips_by_risk, at, 3, 1000),
        "loading": (desk.loading_trucks, at),
        "inbound": (tools.inbound_trucks, at, 2, 60),
        "at_doors": (desk.at_doors, at),
        "heads": (_heads, at),
        "board": (tools.shift_board, at, start, end),
    }
    if clock.real():
        jobs["last_scan"] = (tools.last_scan, at)
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        done = {name: pool.submit(_in_own_connection, job[0], *job[1:]) for name, job in jobs.items()}
        return {name: future.result() for name, future in done.items()}


@app.get("/api/overview")
def overview(as_of: AsOf) -> Overview:
    at = clock.moment(as_of)
    try:
        got = _overviews.get(at, _read_overview) if clock.live() else _read_overview(at)
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return Overview(
        as_of=at.isoformat(),
        clock=clock.reading(*got["range"]),
        summary=dict(got["summary"]),
        trips=got["trips"],
        loading=got["loading"],
        inbound=got["inbound"],
        at_doors=got["at_doors"],
        heads=got["heads"][0],
        board=got["board"],
        last_scan=got.get("last_scan"),
        simulated=True,
    )


def _finite(hours: float) -> float | None:
    return None if hours == float("inf") else round(hours, 2)


class PlanPreview(BaseModel):
    """What moving people would do, to show before anyone asks. Nothing waits for the lead because of it."""

    as_of: str
    moves: list[Move]
    missed_before: int
    missed_after: int
    until: str
    heads: dict[str, int]
    queues: dict[str, int]
    hours: dict[str, float | None]  # to clear each queue with who is there now, None when nobody is
    can: int | None  # parcels an hour the people there can sort, None while the sorter stands
    wait: float | None  # minutes until a parcel that reaches the hub now is sorted, None when nobody can say


@app.get("/api/plan")
def plan_preview(as_of: AsOf) -> PlanPreview:
    """The same plan /api/moves would suggest at `as_of`, without a draft to confirm."""
    at = clock.moment(as_of)
    try:
        floor, outlook = _staffing(at), _outlook(at)
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    best = advise(floor["queues"], floor["heads"], at, outlook)
    look = None if outlook["sorter_down"] else outlook.get("look")
    return PlanPreview(
        as_of=at.isoformat(),
        moves=best["moves"],
        missed_before=best["missed_before"],
        missed_after=best["missed_after"],
        until=best["until"].isoformat(),
        hours={r: _finite(hours_at(r, floor["queues"].get(r, 0), floor["heads"], outlook.get("look"))) for r in ROLES},
        can=can_sort(look, floor["heads"]) if look else None,
        wait=wait_now(look, floor["heads"]) if look else None,
        heads=floor["heads"],
        queues=floor["queues"],
    )


class TruckCauses(BaseModel):
    trip_id: int
    causes: list[str]


@app.get("/api/trucks/{trip_id}/causes")
def truck_causes(trip_id: int, as_of: AsOf, lang: Lang = "th") -> TruckCauses:
    """Why this truck's parcels are still waiting, in words. The rules are the assistant's; no model is asked."""
    trip = next((t for t in _lookup(clock.moment(as_of), 3, 1000) if t["trip_id"] == trip_id), None)
    if trip is None:
        raise HTTPException(status_code=404, detail="ไม่มีรถคันนี้ในอีก 3 ชั่วโมงข้างหน้า")
    return TruckCauses(trip_id=trip_id, causes=[causes.words(c, lang) for c in trip.get("causes", [])])


# LINE. Two ways in. With n8n (integrations/n8n), n8n checks LINE's signature and does all the
# sending, and the endpoints below only answer n8n, which sends the shared SORTDESK_BOT_TOKEN.
# Without it, LINE calls /api/line/webhook directly. Each exists only when its keys are set.
BOT_TOKEN = os.environ.get("SORTDESK_BOT_TOKEN", "").strip()
# the page the cards' button opens
BOARD_URL = os.environ.get("SORTDESK_PUBLIC_URL", "").strip() or None


LINE_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "").strip()
LINE_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
WEBHOOK_MAX_BYTES = guard.MOST_LINE_BODY
line_events = line_webhook.Seen()
if LINE_TOKEN and BOARD_URL:
    threading.Thread(
        target=line_menu.ensure_quietly, args=(LINE_TOKEN, BOARD_URL), daemon=True, name="line-menu"
    ).start()


def now() -> datetime:
    """The moment a LINE question is about: the page's (clock.py)."""
    return clock.moment(clock.now())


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
        trips = [t for t in line.at_risk(_lookup(as_of, hours=3, limit=1000)) if t["trip_id"] not in skip]
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return trips, (line.alert_message(trips, as_of, BOARD_URL, lang) if trips else None)


def _line_card(card: line.Card, lang: str, at: datetime) -> line.Message:
    """What one of the menu's buttons shows. Fixed queries and the planner, so no model is asked."""
    if card == "risk":
        return line.risk_message(_lookup(at, hours=3, limit=1000), at, BOARD_URL, lang)
    if card == "shift":
        with db.connect(at) as conn:
            report = summary.end_of_shift(conn, at)
            to_sort = tools.waiting(conn, at)["to_sort"]
            stop = tools.sorter_stop(conn, at)
        stopped = stop is not None and stop["ended"] is None
        risky = len(line.at_risk(_lookup(at, hours=3, limit=1000)))
        return line.report_message(report, BOARD_URL, {"to_sort": to_sort, "at_risk": risky, "stopped": stopped})
    floor = _staffing(at)
    outlook = _outlook(at)
    floor["look"] = outlook.get("look")
    plan = advise(floor["queues"], floor["heads"], at, outlook)
    if card == "queue":
        with db.connect(at) as conn:
            waits = tools.waiting(conn, at)
        return line.queue_message(floor, waits, plan, at, BOARD_URL, lang)
    return line.moves_message(plan, floor, at, BOARD_URL, lang)


TALK_LASTS_S = 15 * 60  # LINE shows no thread, so after this "and why?" is about nothing in particular
MAX_TALKS = 300
_talks: dict[str, tuple[float, list[Said]]] = {}  # what each LINE user asked last; a restart forgets it


def _talk(who: str) -> list[Said]:
    at, said = _talks.get(who, (0.0, []))
    return said if time.monotonic() - at < TALK_LASTS_S else []


def _own_data() -> bool:
    """Whether a hub's own files are loaded, so LINE does not call its numbers simulated."""
    with db.connect() as conn:
        return tools.own_data(conn)


def _line_reply(event: dict[str, Any]) -> list[line.Message]:
    """The reply to one LINE event. Each LINE user has the same model limits as a visitor."""
    at = now()

    def ask_one(text: str, who: str) -> dict[str, Any]:
        before = _talk(who)
        state, _ = _run_ask(text, at, 3, who, before) if before else _run_ask(text, at, 3, who)
        answer = dict(state["answer"])
        _talks.pop(who, None)
        _talks[who] = (time.monotonic(), [*before, Said(question=text, answer=answer["text"][:1500])][-4:])
        while len(_talks) > MAX_TALKS:
            _talks.pop(next(iter(_talks)), None)
        return answer

    def read(text: str, who: str) -> question.Asked:
        return question.read(text, _hubs(), _talk(who))  # type: ignore[arg-type]

    return line.messages_for(
        event, ask_one, lambda card, lang: _line_card(card, lang, at), BOARD_URL, read, own_data=_own_data
    )


@app.post("/api/line/event")
def line_event(req: LineEvent, authorization: str | None = Header(default=None)) -> LineReply:
    """For n8n: the reply to one LINE webhook event."""
    _bot(authorization)
    return LineReply(messages=_line_reply(req.event))


@app.post("/api/line/webhook")
async def line_webhook_call(
    request: Request, tasks: BackgroundTasks, x_line_signature: str | None = Header(default=None)
) -> dict[str, bool]:
    """LINE calls this. It answers at once, as LINE asks, and replies in the chat afterwards."""
    if not (LINE_SECRET and LINE_TOKEN):
        raise HTTPException(status_code=404)
    body = b""
    async for chunk in request.stream():  # counted as it comes: a chunked call has no content-length to check
        body += chunk
        if len(body) > WEBHOOK_MAX_BYTES:
            raise HTTPException(status_code=413)
    if not line_webhook.signed_by_line(LINE_SECRET, body, x_line_signature):
        raise HTTPException(status_code=401, detail="not signed by LINE")
    # the console's Verify button sends no events
    for event in json.loads(body).get("events", []):
        if line_events.first_time(event.get("webhookEventId")):
            tasks.add_task(line_webhook.reply_to, event, LINE_TOKEN, _line_reply, line_events)
    return {"ok": True}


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


class LineConfirmed(BaseModel):
    outbox_id: int
    retry_key: str  # sent to LINE as X-Line-Retry-Key
    messages: list[dict[str, Any]]


@app.get("/api/line/outbox")
def line_outbox(authorization: str | None = Header(default=None)) -> list[LineConfirmed]:
    """The messages a lead has confirmed on the board and LINE has not had yet."""
    _bot(authorization)
    try:
        rows = outbox.unsent()
        own_data = _own_data() if rows else False
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return [
        LineConfirmed(
            outbox_id=r["outbox_id"],
            retry_key=r["retry_key"],
            messages=[line.confirmed_message(r["message"], r["approved_at"], own_data=own_data)],
        )
        for r in rows
    ]


@app.post("/api/line/outbox/{outbox_id}/sent")
def line_outbox_sent(outbox_id: int, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    """n8n reports that LINE accepted the message."""
    _bot(authorization)
    try:
        return {"marked": outbox.mark_sent(outbox_id)}
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"บันทึกไม่สำเร็จ: {type(exc).__name__}") from exc


class LineReport(BaseModel):
    shift_end: str
    messages: list[dict[str, Any]]


@app.get("/api/line/summary")
def line_summary(authorization: str | None = Header(default=None)) -> LineReport:
    """The report of the last shift that has ended, as one card."""
    _bot(authorization)
    ended, _ = summary.shift_period(now() + timedelta(microseconds=1))  # at 23:00 sharp the evening has ended
    try:
        with db.connect(ended) as conn:
            report = summary.end_of_shift(conn, ended)
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"อ่านข้อมูลไม่สำเร็จ: {type(exc).__name__}") from exc
    return LineReport(shift_end=ended.isoformat(), messages=[line.report_message(report, BOARD_URL)])


# the chat that gets the alerts; without it nothing is ever pushed
LINE_ALERT_TO = os.environ.get("LINE_ALERT_TO", "").strip()
push_gate = line_push.Gate()


class LineChecked(BaseModel):
    status: str  # "off", "too soon" or "checked"
    sent: list[str] = []


def _last_shift_card(ended: datetime) -> line.Message:
    with db.connect(ended) as conn:
        return line.report_message(summary.end_of_shift(conn, ended), BOARD_URL)


def _floor_reader(at: datetime) -> line_push.Reader:
    def moves() -> list[Move]:
        floor = _staffing(at)
        return advise(floor["queues"], floor["heads"], at, _outlook(at))["moves"]

    def stop() -> tools.SorterStop | None:
        with db.connect(at) as conn:
            return tools.sorter_stop(conn, at)

    return line_push.Reader(
        trips=lambda: _lookup(at, hours=3, limit=1000),
        moves=moves,
        stop=stop,
        ended_shift=lambda: summary.shift_period(at + timedelta(microseconds=1))[0],
        report=_last_shift_card,
    )


@app.post("/api/line/check")
def line_check() -> LineChecked:
    """Push what is new to LINE_ALERT_TO. The app does this by itself while it is awake (_check_line_every).

    It needs no key: a caller cannot choose what is sent, to whom or how often, and learns only what kind of
    message went out.
    """
    if not _line_alerts_on():
        return LineChecked(status="off")
    at = now()
    if not push_gate.opens(at):
        return LineChecked(status="too soon")
    return LineChecked(
        status="checked", sent=line_push.check(at, LINE_ALERT_TO, LINE_TOKEN, _floor_reader(at), BOARD_URL)
    )


def _line_alerts_on() -> bool:
    return bool(LINE_TOKEN and LINE_ALERT_TO and clock.live())


LINE_CHECK_EVERY = 20 * 60  # seconds
LINE_CHECK_FROM = 7  # Bangkok; from midnight until then nothing is due, so a free database may sleep


def _check_line_every(seconds: float) -> None:
    time.sleep(60)  # the first visitor after a start goes first
    while True:
        if now().astimezone(clock.BANGKOK).hour >= LINE_CHECK_FROM:
            try:
                line_check()
            except Exception:  # one bad look must not end the alerts until the next restart
                log.exception("could not look for LINE news")
        time.sleep(seconds)


if _line_alerts_on():
    threading.Thread(target=_check_line_every, args=(LINE_CHECK_EVERY,), daemon=True, name="line-alerts").start()


@app.get("/api/outbox")
def outbox_list() -> list[dict[str, Any]]:
    return outbox.recent()


class Me(BaseModel):
    """What the page needs to know about the visitor and the hub before it shows anything."""

    sign_in: bool  # whether there are accounts here
    anyone: bool = False  # whether one of them can sign in: the first is made on the server
    required: bool
    hub: str | None = None
    user: accounts.Account | None = None


Plain = BeforeValidator(_plain)


class LoginRequest(BaseModel):
    username: Annotated[str, Plain, Field(min_length=1, max_length=40)]
    password: Annotated[str, Plain, Field(min_length=1, max_length=200)]


NewPassword = Annotated[str, Plain, Field(min_length=accounts.LEAST_PASSWORD, max_length=200)]
PersonName = Annotated[str, Plain, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class NewAccount(BaseModel):
    # small letters before the pattern is looked at, so that Somchai is taken as somchai
    username: Annotated[
        str, StringConstraints(pattern=f"^{accounts.USERNAME.pattern}$"), Plain, BeforeValidator(_small)
    ]
    name: PersonName
    role: accounts.Role = "lead"
    password: NewPassword


class AccountChange(BaseModel):
    name: PersonName | None = None
    role: accounts.Role | None = None
    disabled: StrictBool | None = None
    password: NewPassword | None = None


class PasswordChange(BaseModel):
    old: Annotated[str, Plain, Field(max_length=200)]
    new: NewPassword


class Hub(BaseModel):
    name: Annotated[str, Plain, StringConstraints(strip_whitespace=True, max_length=60)]


# failed sign-ins in a quarter of an hour: for one name from one address, for one name from anywhere, and from one
# address for any name, which is high because a whole office may share it
_tries_here = accounts.Tries(10)
_tries_for = accounts.Tries(30)
_tries_from = accounts.Tries(100)


def _member(request: Request) -> accounts.Account:
    who = _who(request)
    if who is None:
        raise HTTPException(status_code=401, detail="ต้องเข้าสู่ระบบก่อน")
    return who


Member = Annotated[accounts.Account, Depends(_member)]


def _manager(who: Member) -> accounts.Account:
    if who["role"] != "manager":
        raise HTTPException(status_code=403, detail="เฉพาะผู้จัดการศูนย์")
    return who


Manager = Annotated[accounts.Account, Depends(_manager)]


@app.get("/api/me")
def me(request: Request) -> Me:
    required = accounts.members_only()
    if not accounts.ready():
        return Me(sign_in=False, required=required)
    return Me(
        sign_in=True, anyone=accounts.anyone(), required=required, hub=accounts.hub_name(), user=_who(request)
    )


@app.post("/api/login")
def login(req: LoginRequest, request: Request, response: Response) -> accounts.Account:
    visitor, name = limits.visitor_of(request), req.username.strip().lower()
    here = f"{visitor} {name}"
    if _tries_here.blocked(here) or _tries_for.blocked(name) or _tries_from.blocked(visitor):
        raise HTTPException(status_code=429, detail="ลองหลายครั้งเกินไป รอ 15 นาทีแล้วลองใหม่")
    found = accounts.sign_in(name, req.password) if accounts.ready() else None
    if found is None:
        _tries_here.failed(here)
        _tries_for.failed(name)
        _tries_from.failed(visitor)
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    token, who = found
    _give_cookie(response, request, token)
    return who


def _give_cookie(response: Response, request: Request, token: str) -> None:
    # behind Render's proxy the app itself is asked over http
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    age = accounts.SIGNED_IN_HOURS * 3600
    response.set_cookie(accounts.COOKIE, token, max_age=age, httponly=True, samesite="lax", secure=secure)


@app.post("/api/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    if token := request.cookies.get(accounts.COOKIE):
        accounts.sign_out(token)
    response.delete_cookie(accounts.COOKIE)
    return {"signed_out": True}


@app.post("/api/me/password")
def change_password(req: PasswordChange, who: Member, request: Request, response: Response) -> accounts.Account:
    """Ends every session of the account but this one, which gets a new cookie."""
    if _tries_for.blocked(who["username"]):
        raise HTTPException(status_code=429, detail="ลองหลายครั้งเกินไป รอ 15 นาทีแล้วลองใหม่")
    if accounts.sign_in(who["username"], req.old) is None:
        _tries_for.failed(who["username"])
        raise HTTPException(status_code=403, detail="รหัสผ่านเดิมไม่ถูกต้อง")
    accounts.change(who["account_id"], password=req.new)
    found = accounts.sign_in(who["username"], req.new)
    if found:
        _give_cookie(response, request, found[0])
    return who


@app.get("/api/accounts")
def account_list(_: Manager) -> list[accounts.Account]:
    return accounts.everyone()


@app.post("/api/accounts", status_code=201)
def account_add(req: NewAccount, _: Manager) -> accounts.Account:
    try:
        return accounts.add(req.username, req.name, req.role, req.password)
    except accounts.Taken as exc:
        raise HTTPException(status_code=409, detail="มีชื่อผู้ใช้นี้แล้ว") from exc


@app.patch("/api/accounts/{account_id}")
def account_change(account_id: int, req: AccountChange, _: Manager) -> accounts.Account:
    try:
        row = accounts.change(account_id, req.name, req.role, req.disabled, req.password)
    except accounts.LastManager as exc:
        raise HTTPException(status_code=409, detail="ต้องมีผู้จัดการอย่างน้อยหนึ่งคน") from exc
    if row is None:
        raise HTTPException(status_code=404, detail="ไม่พบบัญชีนี้")
    return row


@app.put("/api/hub")
def hub_name(req: Hub, _: Manager) -> Hub:
    accounts.name_hub(req.name)
    return req


class NoteWritten(BaseModel):
    shift_end: AsOf
    note: Annotated[Text, Field(max_length=2000)]
    seen: datetime | None = Field(default=None, description="written_at of the note on screen, none if it was empty")


class NoteRead(BaseModel):
    shift_end: AsOf
    seen: datetime


@app.get("/api/handover/note")
def handover_note(shift_end: AsOf, _: Member) -> notes.Note | None:
    return notes.read(clock.bangkok(shift_end))


@app.put("/api/handover/note")
def write_handover_note(req: NoteWritten, who: Member) -> notes.Note:
    try:
        return notes.write(clock.bangkok(req.shift_end), req.note, who["name"], req.seen)
    except notes.Changed as exc:
        raise HTTPException(status_code=409, detail="มีคนอื่นแก้บันทึกนี้ไปแล้ว") from exc


@app.post("/api/handover/note/read")
def read_handover_note(req: NoteRead, who: Member) -> notes.Note | None:
    return notes.acknowledge(clock.bangkok(req.shift_end), who["name"], req.seen)


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def no_such_call(path: str) -> None:
    """Below every call there is: a wrong address gets JSON like the rest, not the page's 404."""
    raise HTTPException(status_code=404, detail="ไม่มีที่อยู่นี้")


# The page is the exported Next.js site in web/ (`make web`). It is mounted last so /api wins.
WEB_DIR = Path(os.environ.get("WEB_DIR", Path(__file__).resolve().parents[2] / "web" / "out"))
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
else:

    @app.get("/", response_class=HTMLResponse)
    def missing_page() -> HTMLResponse:
        note = "<p>ยังไม่ได้สร้างหน้าเว็บ รัน make web ก่อน (the page is not built, run make web)</p>"
        return HTMLResponse(note, status_code=503)
