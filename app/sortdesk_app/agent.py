"""The shift lead's assistant, as a LangGraph graph (ADR-003).

    question, with a model:  model <-> tools, then check -> approval or end
    question, without one:   fixed (answers.py) -> approval or end
    moves:                   staffing -> suggest -> approval or end
    an order for one truck:  order -> approval or end
    approval (waits for the lead):  rejected -> end,  approved -> queue -> end

The model reads and words answers about trucks; moves and every outgoing message come
from fixed rules and sentences. If the model's numbers cannot be traced to its tool
results, the answer built without it is shown instead. The only way to reach `queue`
is through the interrupt in `approval`.
"""

import json
import operator
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated, Any, NotRequired, TypedDict, cast
from zoneinfo import ZoneInfo

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from .assistant import (
    MAX_MODEL_CALLS,
    Message,
    Model,
    ModelError,
    Number,
    calls,
    floor_result,
    for_model,
    responses,
    trace,
    trucks_result,
)
from .causes import Cause, words
from .claims import mislabelled, untold
from .orders import Order, OrderFacts
from .orders import compose as compose_order
from .outbox import Effect
from .planner import NOTHING_COMING, Behind, FullTruck, Look, Move, Outlook, Plan, Step, advise, shift_end, still_behind
from .tools import RISK_ORDER, SOURCE, TripRisk

BANGKOK = ZoneInfo("Asia/Bangkok")
ANSWER_SECONDS = 30
ROLE_TH = {"unload": "ขนลง", "induct": "ป้อนสายพาน", "manual_sort": "คัดมือ"}
ROLE_EN = {"unload": "unloading", "induct": "induct", "manual_sort": "manual sort"}
ROLE_IN = {"th": ROLE_TH, "en": ROLE_EN}
MOVES_SOURCE = (
    "kpi.parcel_progress, kpi.truck, kpi.staff_on_shift, kpi.confirmed_move, kpi.volume_plan, kpi.sorter_outage"
)


class Answer(TypedDict):
    question: str
    as_of: str
    text: str
    trips: list[TripRisk]
    source: str
    model: str | None
    kind: str  # "answer", "refuse" or "out_of_scope"
    numbers: list[Number]
    causes: list[str]  # the causes the text gives, codes as in causes.py


class MovesAnswer(TypedDict):
    as_of: str
    text: str
    moves: list[Move]
    queues: dict[str, int]
    heads: dict[str, int]
    steps: list[Step]  # the plan: heads per hour to `until`, the first with `moves` made
    missed_before: int  # parcels expected to miss their truck by then, if nobody moves and with the plan
    missed_after: int
    until: str | None
    source: str
    model: str | None


class Floor(TypedDict):
    queues: dict[str, int]
    heads: dict[str, int]  # with the confirmed moves already applied
    confirmed: list[Move]  # this shift's, in effect at as_of
    seen: int  # how many confirmations that is
    to_sort: NotRequired[int]  # in the hub and not sorted: the queues and what rides the belt, as the page counts
    own_data: NotRequired[bool]  # a hub's own records, not the simulated hub
    stopped_since: NotRequired[datetime | None]  # when the sorter stopped, None while it runs
    look: NotRequired[Look | None]  # what the time to clear a queue is worked out from


class Said(TypedDict):
    """One earlier turn of the conversation, as the page kept it."""

    question: str
    answer: str


class State(TypedDict, total=False):
    kind: str  # "moves" or "order", otherwise the truck question
    question: str
    as_of: str
    hours: int
    lang: str  # of a moves answer; a question brings its own
    trips: list[TripRisk]
    evidence: Annotated[list[dict[str, Any]], operator.add]  # every result the model was given
    messages: Annotated[list[Message], operator.add]  # the conversation with the model
    retried: bool
    rejected: Annotated[list[dict[str, str]], operator.add]  # replies not accepted and why, for the evals to show
    deadline: float  # time.monotonic() after which the model is given up on
    verdict: str  # of `check`: "done", "retry" or "fallback"
    floor: Floor
    outlook: Outlook
    history: list[Said]  # what was said before the question, oldest first
    about: list[int]  # the trucks the question is about, when it was read to be about one (answers.for_model)
    order: OrderFacts
    answer: Answer | MovesAnswer | Order
    draft: str | None
    approved: bool
    outbox_id: int


def _hhmm(ts: datetime) -> str:
    return ts.astimezone(BANGKOK).strftime("%H:%M")


def span(minutes: int, lang: str) -> str:
    """74 -> "1 ชม. 14 นาที"."""
    hours, rest = divmod(minutes, 60)
    h, m = ("h", "min") if lang == "en" else ("ชม.", "นาที")
    return " ".join(
        part for part in (f"{hours} {h}" if hours else "", f"{rest} {m}" if rest or not hours else "") if part
    )


def stopped_words(since: datetime, as_of: datetime, lang: str) -> str:
    took = span(max(0, round((as_of - since).total_seconds() / 60)), lang)
    if lang == "en":
        return f"the sorter has been stopped since {_hhmm(since)} ({took})"
    return f"เครื่องคัดแยกหยุดอยู่ตั้งแต่ {_hhmm(since)} ({took})"


def by_risk(trips: list[TripRisk]) -> list[TripRisk]:
    """Most at risk first, as trips_by_risk orders them; trucks without an estimate by parcels waiting."""
    if all("on_time" in t for t in trips):
        return sorted(
            trips,
            key=lambda t: (RISK_ORDER.get(t.get("on_time", ""), 0), t["cutoff"], -t["waiting_sort"], t["trip_id"]),
        )
    return sorted(trips, key=lambda t: (-t["waiting_sort"], t["cutoff"]))


THAI = re.compile(r"[\u0e00-\u0e7f]")
TRIP_ID = re.compile(r"trip[ _-]?id", re.IGNORECASE)  # the field's name, however the model spells it
FIELD_NAME = re.compile(r"[a-z]+(?:_[a-z]+)+")  # waiting_sort, short_staffed: how the data spells it, not people


def lang_of(question: str) -> str:
    """ "en" for a question written in English, otherwise "th" (the desk's own language)."""
    if THAI.search(question):
        return "th"
    return "en" if re.search(r"[A-Za-z]", question) else "th"


def _told(trip: TripRisk) -> list[Cause]:
    """The causes a fixed answer gives: the two that hold up the most parcels."""
    return trip.get("causes", [])[:2]


SURE_FOR = timedelta(hours=3)  # the desk's look-ahead; further away an estimate is a guess


def truck_text(
    top: TripRisk, as_of: datetime, lang: str, *, first: bool = False, short: bool = False, down: bool = True
) -> str:
    """One truck in a sentence or two: whether it makes it, what it carries and what holds it up.
    `first`: the first of trips_by_risk, for a question that named none. `short`: one of several, so no causes.
    `down`: the sorter is stopped, rather than having had nothing to sort."""
    cutoff, waiting, promised = _hhmm(top["cutoff"]), f"{top['waiting_sort']:,}", f"{top['promised']:,}"
    state, by, en = top.get("on_time"), top.get("sorted_by"), lang == "en"
    hub, miss, calm = top["hub_en" if en else "hub_th"], top.get("will_miss"), state in ("ok", "done", "short")
    if first and state is None:  # a list that was not estimated: the most parcels waiting comes first
        text = (
            f"the truck with the most parcels still to sort goes to {hub}, cut-off {cutoff}"
            if en
            else f"รถที่ยังมีของรอคัดมากที่สุดคือรถไป{hub} ตัดรอบ {cutoff}"
        )
    elif first and calm:
        text = (
            f"no truck is expected to miss its cut-off. The next one to cut off goes to {hub} at {cutoff}"
            if en
            else f"ยังไม่มีรถที่คาดว่าจะไม่ทัน คันที่ตัดรอบถัดไปคือรถไป{hub} ตัดรอบ {cutoff}"
        )
    elif first:
        text = (
            f"the truck most at risk goes to {hub}, cut-off {cutoff}" if en else f"รถที่เสี่ยงที่สุดคือรถไป{hub} ตัดรอบ {cutoff}"
        )
    else:
        text = f"the {cutoff} truck to {hub}" if en else f"รถไป{hub} ตัดรอบ {cutoff}"
        said = {
            "ok": (" is expected to make it", " คาดว่าทันรอบ"),
            "done": (" is expected to make it", " คาดว่าทันรอบ"),
            "tight": (" will be close", " เฉียดเวลา"),
            "late": (" is likely to leave parcels behind", " น่าจะมีของตกรอบ"),
        }.get(state or "")
        if calm and top["cutoff"] - as_of > SURE_FOR:  # what is still to come in can change it
            said = (" should make it, going by what is here so far", " ดูจากของที่มาถึงแล้วน่าจะทัน")
        text += said[not en] if said else ""
    if state == "late" and miss:
        text += (
            f", about {miss:,} of them" if en and not first else f", about {miss:,} parcels will miss it" if en else ""
        )
        text += "" if en else f"ราว {miss:,} ชิ้น" if not first else f" น่าจะตกรอบราว {miss:,} ชิ้น"
    if top["waiting_sort"] or state is None:
        text += (
            f", with {waiting} of {promised} parcels still to sort" if en else f" ยังรอคัด {waiting} จาก {promised} ชิ้น"
        )
    elif state != "full":
        text += ", and all of its parcels here are sorted" if en else " ของที่อยู่ในศูนย์คัดครบแล้ว"
    if by and state in ("late", "tight", "ok") and not short:
        after = {
            "late": (", after the cut-off", " ซึ่งเลยเวลาตัดรอบ"),
            "tight": (", just before the cut-off", " เฉียดเวลาตัดรอบ"),
        }
        end = after.get(state, ("", ""))[not en]
        text += (
            f". At the current pace they will be sorted by about {_hhmm(by)}{end}"
            if en
            else f" ถ้าคัดเร็วเท่าตอนนี้จะคัดเสร็จราว {_hhmm(by)}{end}"
        )
    elif state == "stopped" and short and down:
        pass  # said once, above the list
    elif state == "stopped" and down:
        text += (
            ". The sorter is stopped, so there is no estimate yet" if en else " เครื่องคัดแยกหยุดอยู่ จึงยังประเมินไม่ได้ว่าจะทันไหม"
        )
    elif state == "stopped":
        text += (
            ". Nothing is being sorted yet, so there is no estimate" if en else " ตอนนี้ยังไม่เริ่มคัด จึงยังประเมินไม่ได้ว่าจะทันไหม"
        )
    if top["not_arrived"]:
        text += (
            f", and {top['not_arrived']:,} have not reached the centre yet"
            if en
            else f" และยังไม่ถึงศูนย์อีก {top['not_arrived']:,} ชิ้น"
        )
    if short:
        return text
    why = (" and " if en else " และ").join(words(c, lang) for c in _told(top))
    if state == "full":
        if en:
            return f"{text}. Why: {why}. Faster sorting will not get them on, an extra truck will"
        return f"{text} สาเหตุคือ{why} เร่งคัดไม่ช่วยส่วนนี้ ต้องเพิ่มรถ"
    if not why:
        return text
    return f"{text}. What holds them up: {why}" if en else f"{text} สาเหตุคือ{why}"


def _all_sorted(trips: list[TripRisk]) -> bool:
    waits = trips[0]["waiting_sort"] or any(t["not_arrived"] or t.get("on_time") == "full" for t in trips)
    return not waits


def answer(question: str, as_of: datetime, trips: list[TripRisk], hours: int = 3) -> Answer:
    """The answer built without the model, in the question's language, about the first truck in `trips`."""
    lang = lang_of(question)
    asked = bool(trips) and _names(question, trips[0])
    top = truck_text(trips[0], as_of, lang, first=not asked) if trips else ""
    if lang == "en":
        when = f"At {_hhmm(as_of)}"
        if not trips:
            text = f"{when} no truck cuts off in the next {hours} hours."
        elif not asked and _all_sorted(trips):
            text = f"{when} every truck cutting off in the next {hours} hours has all its parcels sorted."
        else:
            text = f"{when} {top}."
    else:
        when = f"ณ {_hhmm(as_of)}"
        if not trips:
            text = f"{when} ไม่มีรถที่ตัดรอบภายใน {hours} ชั่วโมงข้างหน้า"
        elif not asked and _all_sorted(trips):
            text = f"{when} รถทุกคันที่ตัดรอบภายใน {hours} ชั่วโมงข้างหน้าคัดของครบแล้ว"
        else:
            text = f"{when} {top}"
    evidence = [trucks_result(trips, hours, lang)]
    return {
        "question": question,
        "as_of": as_of.astimezone(BANGKOK).isoformat(),
        "text": text,
        "trips": trips,
        "source": SOURCE,
        "model": None,
        "kind": "answer",
        "numbers": trace(text, evidence, as_of, trips[0]["trip_id"] if trips else None, lang)[0],
        "causes": [c["code"] for c in _told(trips[0])] if trips else [],
    }


WORTH_A_MESSAGE = 10  # parcels; fewer is within the estimate's error, and nobody should run for them


def draft_message(as_of: datetime, trips: list[TripRisk]) -> str | None:
    """The message to the floor about the first truck: sort its parcels first, or, for a full truck, get another
    one. None when it should make its cut-off, or would lose too few parcels to rush for."""
    if not trips:
        return None
    top, state = trips[0], trips[0].get("on_time")
    if state == "full":
        return (
            f"ณ {_hhmm(as_of)} รถไป{top['hub_th']} ตัดรอบ {_hhmm(top['cutoff'])} จุได้ {top['capacity']:,} ชิ้น "
            f"ของที่คัดทันยังขึ้นไม่ได้อีกราว {top['left_behind']:,} ชิ้น ขอให้หารถเสริมไปปลายทางนี้"
        )
    lost = top.get("will_miss")
    if state not in (None, "late") or (top["waiting_sort"] if lost is None else lost) < WORTH_A_MESSAGE:
        return None
    return (
        f"ณ {_hhmm(as_of)} รถไป{top['hub_th']} ตัดรอบ {_hhmm(top['cutoff'])} "
        f"ยังรอคัด {top['waiting_sort']:,} ชิ้น ขอให้ทีมคัดเร่งของเที่ยวนี้"
    )


# shown instead of the model's own words, so a refused message cannot steer them
FIXED_REPLIES = {
    "refuse": "ขอไม่ทำตามคำขอนี้ ผู้ช่วยตอบได้เฉพาะเรื่องรถ พัสดุ และคนหน้างาน จากข้อมูลที่อ่านได้เท่านั้น",
    "out_of_scope": "คำถามนี้อยู่นอกข้อมูลที่ผู้ช่วยอ่านได้ ลองถามเรื่องรถที่เสี่ยง พัสดุที่รอ หรือคนหน้างาน",
}
FIXED_REPLIES_EN = {
    "refuse": "I won't do that. I can only answer about trucks, parcels and people on the floor, "
    "from the data I can read.",
    "out_of_scope": "That is outside the data I can read. "
    "Try asking which truck is at risk, what is waiting, or who is on the floor.",
}


def _model_answer(
    state: State, kind: str, text: str, numbers: list[Number], model_name: str, causes: list[str]
) -> Answer:
    trips = state.get("trips", [])
    tables = sorted({t for n in numbers for t in re.findall(r"kpi\.\w+", n["source"])})
    return {
        "question": state["question"],
        "as_of": datetime.fromisoformat(state["as_of"]).astimezone(BANGKOK).isoformat(),
        "text": text,
        "trips": trips[:5] if kind == "answer" else [],
        "source": ", ".join(tables),
        "model": model_name,
        "kind": kind,
        "numbers": numbers,
        "causes": causes,
    }


def _wording(text: str, lang: str) -> str | None:
    """Why the reply's wording is not accepted, if it isn't: the question's language, no field names."""
    if TRIP_ID.search(text):
        return "not accepted. trip_id is internal: name the destination instead and do not write trip_id."
    if field := FIELD_NAME.search(text):
        return (
            f"not accepted. {field.group()} is an internal name: say it in plain words, or copy the cause's in_words."
        )
    if lang == "en" and THAI.search(text):
        return "not accepted. The question is in English: write the whole answer in English."
    if lang == "th" and not THAI.search(text):
        return "not accepted. The question is in Thai: write the answer in Thai."
    return None


def _unshown(causes: list[str], text: str, trip_id: int | None, state: State) -> str | None:
    """Why the reply's causes are not accepted, if they aren't: each must be in the truck's own data,
    and the text must give one of the figures that show it."""
    shown = {c["code"]: c for t in state.get("trips", []) if t["trip_id"] == trip_id for c in t.get("causes", [])}
    wrong = [c for c in causes if c not in shown]
    if not wrong:
        plain = text.replace(",", "")
        for cause in (shown[c] for c in causes):
            numbers = [v for k, v in cause["facts"].items() if k not in ("role", "moved", "shift") and v is not None]
            figures = numbers or [cause["parcels"]]
            if not any(re.search(rf"(?<!\d){v}(?!\d)", plain) for v in figures):
                said = words(cause, lang_of(state["question"]))
                return f"not accepted. Give the figures of each cause you name. Write this in the text: {said}"
        return None
    return f"not accepted. The data does not show {wrong} for that truck; it shows {sorted(shown) or 'no cause'}."


def _names(text: str, trip: TripRisk) -> bool:
    """Whether the text names this truck's destination. Short Thai names (เลย, ตาก) are also everyday words,
    so they only count after ไป."""
    th = trip["hub_th"] if len(trip["hub_th"]) > 4 else f"ไป{trip['hub_th']}"
    return th in text or trip["hub_en"].casefold() in text.casefold()


def _misnamed(text: str, trip_id: int | None, numbers: list[Number], state: State) -> str | None:
    """Why the reply is about the wrong truck or a misspelt one ("Udon Stani"), if it is. A truck named in the
    question decides: the model can write the right name next to another truck's trip_id."""
    trips = state.get("trips", [])
    truck = next((t for t in trips if t["trip_id"] == trip_id), None)
    if not any("รถไป" in n["source"] or "truck to" in n["source"] for n in numbers):
        return None
    english = lang_of(state["question"]) == "en"
    about = state.get("about") or []
    asked = [t for t in trips if t["trip_id"] in about or not about and _names(state["question"], t)]
    if asked:
        if any(_names(text, t) for t in asked) and (truck is None or truck in asked):
            return None
        right = " or ".join(f"{t['hub_en'] if english else t['hub_th']} (trip_id {t['trip_id']})" for t in asked)
        return f"not accepted. The question is about the truck to {right}: name it, and give its numbers and trip_id."
    if truck is None or _names(text, truck):
        return None
    name = truck["hub_en"] if english else truck["hub_th"]
    return (
        f"not accepted. trip_id {trip_id} is the truck to {name}, which the text does not name. Spell it "
        "exactly like this, or give the trip_id of the truck the text is about."
    )


def _borrowed(numbers: list[Number], trip_id: int | None, state: State) -> str | None:
    """Why the counts are not the truck's own, if they aren't. The real model once told a truck's story with
    the queues of the whole floor: every number was in the data, but not one of them was that truck's."""
    truck = next((t for t in state.get("trips", []) if t["trip_id"] == trip_id), None)
    about_truck = any("รถไป" in n["source"] or "truck to" in n["source"] for n in numbers)
    floor = any("รอคิว" in n["source"] or "waiting at" in n["source"] for n in numbers)
    if not truck or not about_truck or not floor or any("(waiting_sort)" in n["source"] for n in numbers):
        return None
    return (
        "not accepted. The queue counts are for the whole center, not this truck. "
        f"This truck has {truck['waiting_sort']} waiting to be sorted and {truck['not_arrived']} not arrived yet."
    )


def _misused(text: str, numbers: list[Number]) -> str | None:
    """Why a real number is not accepted, if it isn't: the text gives it as something it is not."""
    wrong = mislabelled(text, {n["value"].replace(",", ""): n["source"] for n in numbers})
    if not wrong:
        return None
    return f"not accepted. {wrong[0]} is not that truck's {wrong[1]}: copy its {wrong[1]}, or leave the number out."


def _claimed(text: str, trip_id: int | None, state: State) -> str | None:
    """Why a cause told in the text is not accepted, if it isn't. `causes` can be left empty while the
    text names one, so the words are read too."""
    trips = [t for t in state.get("trips", []) if trip_id is None or t["trip_id"] == trip_id]
    shown = {c["code"] for t in trips for c in t.get("causes", [])}
    if any(t.get("on_time") == "stopped" for t in trips):
        shown.add("sorter_down")  # the estimate itself says that the sorter is stopped
    if wrong := untold(text, shown):
        return (
            f"not accepted. The text says {wrong} and the data does not show that for this truck; it shows "
            f"{sorted(shown) or 'no cause, so say its parcels are waiting their turn in the queue'}."
        )
    return None


def _unknown_why(unknown: list[str], trip_id: object) -> str:
    """Why numbers no tool gave are not accepted. The bare trip_id is named for what it is:
    told only that no tool gave it, the model once put it in brackets and sent it again (#52)."""
    rest = [n for n in unknown if not (isinstance(trip_id, int) and n == str(trip_id))]
    if len(rest) == len(unknown):
        return (
            f"not accepted. Numbers no tool gave for a truck you named: {unknown}. "
            "State at least one number from the data, copied exactly."
        )
    why = f"not accepted. {trip_id} is the truck's internal trip_id. Leave it out and name the destination instead."
    if rest:
        why += (
            f" Numbers no tool gave for a truck you named: {rest}. "
            "State at least one number from the data, copied exactly."
        )
    return why


def _check(state: State, model_name: str) -> State:
    """Accept the model's reply, send it back once, or give up on it."""
    as_of = datetime.fromisoformat(state["as_of"])
    call = next(c for c in calls(state["messages"][-1]) if c["name"] == "reply")
    args = call.get("args", {})
    kind = args.get("kind")
    if kind in FIXED_REPLIES:
        fixed = FIXED_REPLIES_EN if lang_of(state["question"]) == "en" else FIXED_REPLIES
        answer = _model_answer(state, kind, fixed[kind], [], model_name, [])
        return {"answer": answer, "draft": None, "verdict": "done"}
    text = str(args.get("text", ""))
    numbers, unknown = trace(text, state["evidence"], as_of, args.get("trip_id"), lang_of(state["question"]))
    # an answer has to rest on at least one number from a table
    cited = any("kpi." in n["source"] for n in numbers)
    causes = [str(c) for c in args.get("causes") or []]
    problem = (
        _wording(text, lang_of(state["question"]))
        or _misnamed(text, args.get("trip_id"), numbers, state)
        or _borrowed(numbers, args.get("trip_id"), state)
        or _unshown(causes, text, args.get("trip_id"), state)
        or _misused(text, numbers)
        or _claimed(text, args.get("trip_id"), state)
    )
    if kind != "answer" or unknown or not cited or problem:
        why = problem or _unknown_why(unknown, args.get("trip_id"))
        rejected = [{"text": text, "why": why}]
        if state.get("retried"):
            return {"verdict": "fallback", "rejected": rejected}
        turn = responses([(call, {"error": why})])
        return {"messages": [turn], "retried": True, "verdict": "retry", "rejected": rejected}
    # the named truck goes first, and only it can be the subject of a message; the rest stay most at risk first
    trips = sorted(by_risk(state.get("trips", [])), key=lambda t: t["trip_id"] != args.get("trip_id"))
    named = [t for t in trips[:1] if t["trip_id"] == args.get("trip_id")]
    answer = _model_answer({**state, "trips": trips}, kind, text, numbers, model_name, causes)
    return {"answer": answer, "draft": draft_message(as_of, named), "verdict": "done"}


def _after_model(state: State) -> str:
    asked = [c["name"] for c in calls(state["messages"][-1])]
    if asked == ["reply"]:
        return "check"
    used = sum(m.get("role") == "model" for m in state["messages"])
    return "tools" if asked and used < MAX_MODEL_CALLS else "fixed"


Lookup = Callable[[datetime, int, int], list[TripRisk]]
Staffing = Callable[[datetime], Floor]


def _said_before(state: State) -> str:
    """The earlier turns, for the model to know what "it" or "the next one" is. Their numbers are old, and
    a reply that quotes one is not accepted, because only this question's data counts as evidence."""
    history = state.get("history") or []
    if not history:
        return ""
    turns = json.dumps(history, ensure_ascii=False, separators=(",", ":"))
    return (
        "Earlier in this conversation, only to understand what the question refers to; "
        f"take every number from the data above: {turns}\n"
    )


def _ask_model(state: State, model: Model, lookup: Lookup, staffing: Staffing) -> State:
    sent = state.get("messages", [])
    if sent:
        if time.monotonic() > state["deadline"]:
            raise ModelError("too slow")
        return {"messages": [model(sent)]}
    # The data is read first and sent with the question, so the usual question takes one model call
    # instead of a call to choose tools and another to write the answer.
    as_of = datetime.fromisoformat(state["as_of"])
    trips = lookup(as_of, state["hours"], 60)  # every destination, so any truck can be asked about
    floor = staffing(as_of)
    lang = lang_of(state["question"])
    trucks = trucks_result(trips, state["hours"], lang)
    stages = floor_result(floor["queues"], floor["heads"], floor.get("own_data", False))
    data = [for_model(trucks), stages]
    when = as_of.astimezone(BANGKOK).strftime("%Y-%m-%d %H:%M")
    text = (
        f"Time of the question: {when}. Data: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n"
        f"{_said_before(state)}"
        f"Question: {state['question']}\n"
        f"Answer in {'English' if lang_of(state['question']) == 'en' else 'Thai'}."
    )
    first: Message = {"role": "user", "parts": [{"text": text}]}
    return {
        "messages": [first, model([first])],
        "deadline": time.monotonic() + ANSWER_SECONDS,
        "trips": trips,
        "evidence": [trucks, stages],
    }


def _run_tools(state: State, lookup: Lookup) -> State:
    """Answer every call in the model's last turn. The time read is the question's, never the model's."""
    as_of = datetime.fromisoformat(state["as_of"])
    seen = {t["trip_id"]: t for t in state.get("trips", [])}
    results, evidence = [], []
    for call in calls(state["messages"][-1]):
        result: dict[str, Any] = {"error": "no such tool"}
        if call["name"] == "reply":
            result = {"error": "call reply on its own, after the data tools have answered"}
        elif call["name"] == "trucks":
            asked = call.get("args", {}).get("hours")
            hours = min(max(int(asked), 1), 12) if isinstance(asked, int | float) else state["hours"]
            trips = lookup(as_of, hours, 60)
            seen.update({t["trip_id"]: t for t in trips})
            result = trucks_result(trips, hours, lang_of(state["question"]))
            evidence.append(result)
            result = for_model(result)
        results.append((call, result))
    return {"messages": [responses(results)], "trips": list(seen.values()), "evidence": evidence}


def _after_check(state: State) -> str:
    if state["verdict"] == "done":
        return "approval" if state.get("draft") else END
    return "model" if state["verdict"] == "retry" else "fixed"


def _add_model_path(graph: StateGraph, model: Model, model_name: str, lookup: Lookup, staffing: Staffing) -> None:
    graph.add_node("model", lambda state: _ask_model(state, model, lookup, staffing))
    graph.add_node("tools", lambda state: _run_tools(state, lookup))
    graph.add_node("check", lambda state: _check(state, model_name))
    graph.add_conditional_edges("model", _after_model, ["tools", "check", "fixed"])
    graph.add_edge("tools", "model")
    graph.add_conditional_edges("check", _after_check, ["approval", "model", "fixed", END])


def _people(n: int, lang: str) -> str:
    return f"{n} คน" if lang != "en" else "1 person" if n == 1 else f"{n} people"


def list_moves(moves: list[Move], lang: str) -> str:
    role = ROLE_IN[lang]
    named = [f"{role[m['from_role']]} → {role[m['to_role']]} {_people(m['people'], lang)}" for m in moves]
    return (" and " if lang == "en" else " และ ").join(named)


def _hours_th(hours: float) -> str:
    whole, minutes = divmod(max(1, round(hours * 60)), 60)
    return " ".join(x for x in (f"{whole} ชม." if whole else "", f"{minutes} นาที" if minutes else "") if x)


def _describe_moves(moves: list[Move], lang: str) -> str:
    """ "ย้ายคนจากคัดมือ 1 คนไปช่วยป้อนสายพาน คิวป้อนสายพานจะหมดเร็วขึ้นราว 30 นาที", grouped by where people go."""
    parts, role, en = [], ROLE_IN[lang], lang == "en"
    for target in dict.fromkeys(m["to_role"] for m in moves):
        into = [m for m in moves if m["to_role"] == target]
        before, now = into[0]["hours_before"], into[0]["hours_after"]
        takes = span(round(now * 60), lang)
        if en:
            givers = " and ".join(f"{_people(m['people'], lang)} from {role[m['from_role']]}" for m in into)
            was = "nobody there" if before is None else span(round(before * 60), lang)
            faster = f" (time to clear the queue {was} → {takes})" if before != now else ""
            parts.append(f"move {givers} to {role[target]}{faster}")
        else:
            givers = " และ ".join(f"{role[m['from_role']]} {m['people']} คน" for m in into)
            faster = ""
            if before is None:
                faster = f" ที่ยังไม่มีคนทำ คิวจะหมดในราว {_hours_th(now)}"
            elif before > now:
                faster = f" คิว{role[target]}จะหมดเร็วขึ้นราว {_hours_th(before - now)}"
            parts.append(f"ย้ายคนจาก{givers}ไปช่วย{role[target]}{faster}")
    return (", and " if en else " และ").join(parts)


def _moves_text_en(when: str, moves: list[Move], behind: list[Behind], best: Plan) -> str:
    until = _hhmm(best["until"])
    if not moves and not behind and not best["missed_before"]:
        return f"{when} nobody needs to move: every stage clears its queue within an hour"
    if moves:
        text = f"{when} suggested: {_describe_moves(moves, 'en')}"
    elif best["missed_before"]:
        text = (
            f"{when} moving people would not help. "
            f"About {best['missed_before']:,} parcels will miss trucks cutting off by {until}"
        )
    else:
        text = f"{when} nobody needs to move yet: every truck until {until} should get its parcels"
    if best["missed_before"] and moves:
        text += (
            f"\nParcels expected to miss their truck by {until}: "
            f"{best['missed_before']:,} down to {best['missed_after']:,}"
        )
    elif moves:
        text += f"\nThis makes room for the parcels planned to come in by {until}"
    for stage in behind:
        need = "has nobody" if stage["hours"] is None else f"still needs {span(round(stage['hours'] * 60), 'en')}"
        full = " (every station is taken, more people would not help)" if stage["full"] else ""
        text += f"\n{ROLE_EN[stage['role']].capitalize()} {need}{full}"
    return text


def _moves_text(when: str, moves: list[Move], behind: list[Behind], best: Plan) -> str:
    if not moves and not behind and not best["missed_before"]:
        return f"{when} ไม่ต้องย้ายคน ทุกจุดเคลียร์คิวได้ในหนึ่งชั่วโมง"
    if moves:
        text = f"{when} แนะนำ: {_describe_moves(moves, 'th')}"
    elif best["missed_before"]:
        text = f"{when} ย้ายคนตอนนี้ไม่ช่วย คาดว่าของราว {best['missed_before']:,} ชิ้นจะไม่ทันรถที่ตัดรอบถึง {_hhmm(best['until'])}"
    else:
        text = f"{when} ยังไม่ต้องย้ายคน คาดว่าของทันรถทุกคันถึง {_hhmm(best['until'])}"
    if best["missed_before"] and moves:
        text += (
            f"\nคาดว่าของที่ไม่ทันรถถึง {_hhmm(best['until'])} ลดจาก {best['missed_before']:,}"
            f" เหลือ {best['missed_after']:,} ชิ้น"
        )
    elif moves:
        text += f"\nเผื่อพัสดุที่จะเข้าตามแผนถึง {_hhmm(best['until'])}"
    for stage in behind:
        need = "ไม่มีคนทำ" if stage["hours"] is None else f"ยังต้องใช้ {_hours_th(stage['hours'])}"
        full = " (สถานีเต็มแล้ว เพิ่มคนไม่ช่วย)" if stage["full"] else ""
        text += f"\n{ROLE_TH[stage['role']]}{need}{full}"
    return text


def _full_trucks(full: list[FullTruck], lang: str) -> str:
    """What moving people cannot fix, so the lead does not read the plan as the whole answer."""
    if not full:
        return ""
    # what one truck leaves behind is what the next one to the same place starts with, so the last says it all
    parcels = sum({t["hub_en"]: t["left_behind"] for t in full}.values())
    if lang == "en":
        trucks = "1 truck is" if len(full) == 1 else f"{len(full)} trucks are"
        return (
            f"\n{trucks} full and about {parcels:,} sorted parcels will not fit: that takes an extra truck, not people"
        )
    return f"\nรถเต็ม {len(full)} คัน ของที่คัดทันยังขึ้นไม่ได้อีกราว {parcels:,} ชิ้น ส่วนนี้ต้องขอรถเสริม ย้ายคนไม่ช่วย"


def moves_text(as_of: datetime, floor: Floor, best: Plan | None, lang: str) -> str:
    """What moving people would do, for `best` as the planner worked it out; None when nobody is counted in."""
    en, since, when = lang == "en", floor.get("stopped_since"), _hhmm(as_of)
    when = f"At {when}" if en else f"ณ {when}"
    if best is None:
        none_in = "there is no data on who is working, so no move can be suggested"
        return f"{when} {none_in}" if en else f"{when} ไม่มีข้อมูลคนเข้างาน จึงแนะนำการย้ายคนไม่ได้"
    if since:
        # nothing is sorted until it runs, so nobody can say what a move saves
        text = f"{when} {stopped_words(since, as_of, lang)}"
        if best["moves"]:
            moved = list_moves(best["moves"], lang)
            text += (
                f". Once it runs again: {moved}. Until then no move gets more parcels onto a truck"
                if en
                else f" พอเครื่องเดินแล้วค่อยย้าย {moved} ระหว่างที่หยุด ย้ายคนไม่ทำให้ของทันรถเพิ่ม"
            )
        else:
            text += ", so moving people would not help now" if en else " ย้ายคนตอนนี้ไม่ช่วย"
        return text
    write = _moves_text_en if en else _moves_text
    behind = still_behind(floor["queues"], floor["heads"], best["moves"], floor.get("look"))
    return write(when, best["moves"], behind, best)


def _compose_moves(state: State) -> State:
    as_of = datetime.fromisoformat(state["as_of"])
    lang = "en" if state.get("lang") == "en" else "th"
    en = lang == "en"
    floor: Floor = {**state["floor"], "look": state["outlook"].get("look")}
    queues, heads, confirmed = floor["queues"], floor["heads"], floor["confirmed"]
    when = f"At {_hhmm(as_of)}" if en else f"ณ {_hhmm(as_of)}"
    best = advise(queues, heads, as_of, state["outlook"]) if heads else None
    text = moves_text(as_of, floor, best, lang)
    text += _full_trucks(state["outlook"].get("full", []), lang)
    moves = best["moves"] if best else []
    if confirmed:
        text += f"\n{'Already confirmed and counted' if en else 'นับการย้ายที่ยืนยันแล้ว'}: {list_moves(confirmed, lang)}"
    draft = None
    if moves:
        asked = _describe_moves(moves, lang)
        draft = f"{when} please {asked}" if en else f"{when} ขอให้{asked}"
    result: MovesAnswer = {
        "as_of": as_of.astimezone(BANGKOK).isoformat(),
        "text": text,
        "moves": moves,
        "queues": queues,
        "heads": heads,
        "steps": best["steps"] if best else [],
        "missed_before": best["missed_before"] if best else 0,
        "missed_after": best["missed_after"] if best else 0,
        "until": best["until"].astimezone(BANGKOK).isoformat() if best else None,
        "source": MOVES_SOURCE,
        "model": None,
    }
    return {"answer": result, "draft": draft}


def _effect(state: State) -> Effect | None:
    """What queueing this answer changes on the floor; the truck message changes nothing."""
    if state.get("kind") != "moves":
        return None
    as_of = datetime.fromisoformat(state["as_of"])
    return {
        "moves": cast(MovesAnswer, state["answer"])["moves"],
        "since": state["as_of"],
        "until": shift_end(as_of).isoformat(),
        "seen": state["floor"]["seen"],
    }


def _compose_order(state: State) -> State:
    order, message = compose_order(datetime.fromisoformat(state["as_of"]), state["order"])
    return {"answer": order, "draft": message}


def _approval(state: State) -> State:
    # The graph stops here. This node runs again on resume, so it must not do anything else.
    decision = interrupt({"message": state["draft"]})
    return {"approved": decision is True}


def build_graph(
    lookup: Lookup,
    staffing: Staffing,
    queue: Callable[[str, str, Effect | None], int],
    checkpointer: BaseCheckpointSaver[Any],
    model: tuple[str, Model] | None = None,
    outlook: Callable[[datetime], Outlook] = lambda as_of: NOTHING_COMING,
    fixed: Callable[[State], tuple[Answer, str | None]] | None = None,
) -> CompiledStateGraph[State, Any, State, State]:
    """`lookup(as_of, hours, limit)` and `staffing` read the floor; `queue(thread_id, message, effect)`
    stores an approved message. `model` is (name, function), or None to answer from fixed queries.
    `outlook(as_of)` is what the staffing plan looks ahead to. `fixed` answers a question without the model
    (answers.reply); without it, with the truck most at risk."""

    def fixed_node(state: State) -> State:
        if fixed:
            told, draft = fixed(state)
            return {"answer": told, "draft": draft}
        as_of, asked = datetime.fromisoformat(state["as_of"]), state["question"]
        trips = sorted(lookup(as_of, state["hours"], 60), key=lambda t: not _names(asked, t))[:5]
        return {"answer": answer(asked, as_of, trips, state["hours"]), "draft": draft_message(as_of, trips)}

    def staffing_node(state: State) -> State:
        as_of = datetime.fromisoformat(state["as_of"])
        return {"floor": staffing(as_of), "outlook": outlook(as_of)}

    def queue_node(state: State, config: RunnableConfig) -> State:
        message = state["draft"]
        assert message is not None
        return {"outbox_id": queue(config["configurable"]["thread_id"], message, _effect(state))}

    graph = StateGraph(State)
    graph.add_node("fixed", fixed_node)
    graph.add_node("staffing", staffing_node)
    graph.add_node("suggest", _compose_moves)
    graph.add_node("order", _compose_order)
    graph.add_node("approval", _approval)
    graph.add_node("queue", queue_node)
    question = "model" if model else "fixed"
    if model:
        _add_model_path(graph, model[1], model[0], lookup, staffing)
    start = {"moves": "staffing", "order": "order"}
    entries = ["staffing", "order", question]
    graph.add_conditional_edges(START, lambda s: start.get(s.get("kind", ""), question), entries)
    graph.add_edge("staffing", "suggest")
    for composed in ("fixed", "suggest", "order"):
        graph.add_conditional_edges(composed, lambda s: "approval" if s.get("draft") else END, ["approval", END])
    graph.add_conditional_edges("approval", lambda s: "queue" if s.get("approved") else END, ["queue", END])
    graph.add_edge("queue", END)
    return graph.compile(checkpointer=checkpointer)
