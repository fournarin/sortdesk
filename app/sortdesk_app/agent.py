"""The shift lead's assistant, as a LangGraph graph (ADR-003).

    question, with a model:  model <-> tools, then check -> approval or end
    question, without one:   lookup -> compose -> approval or end
    moves:                   staffing -> suggest -> approval or end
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
from datetime import datetime
from typing import Annotated, Any, TypedDict, cast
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
    responses,
    trace,
    trucks_result,
)
from .outbox import Effect
from .planner import Behind, Move, shift_end, still_behind, suggest_moves
from .tools import SOURCE, TripRisk

BANGKOK = ZoneInfo("Asia/Bangkok")
ANSWER_SECONDS = 30
ROLE_TH = {"unload": "ขนลง", "induct": "ป้อนสายพาน", "manual_sort": "คัดมือ"}
MOVES_SOURCE = "kpi.parcel_progress, kpi.staff_on_shift, kpi.confirmed_move"


class Answer(TypedDict):
    question: str
    as_of: str
    text: str
    trips: list[TripRisk]
    source: str
    model: str | None
    kind: str  # "answer", "refuse" or "out_of_scope"
    numbers: list[Number]


class MovesAnswer(TypedDict):
    as_of: str
    text: str
    moves: list[Move]
    queues: dict[str, int]
    heads: dict[str, int]
    source: str
    model: str | None


class Floor(TypedDict):
    queues: dict[str, int]
    heads: dict[str, int]  # with the confirmed moves already applied
    confirmed: list[Move]  # this shift's, in effect at as_of
    seen: int  # how many confirmations that is


class State(TypedDict, total=False):
    kind: str  # "moves", otherwise the truck question
    question: str
    as_of: str
    hours: int
    trips: list[TripRisk]
    evidence: Annotated[list[dict[str, Any]], operator.add]  # every result the model was given
    messages: Annotated[list[Message], operator.add]  # the conversation with the model
    retried: bool
    deadline: float  # time.monotonic() after which the model is given up on
    verdict: str  # of `check`: "done", "retry" or "fallback"
    floor: Floor
    answer: Answer | MovesAnswer
    draft: str | None
    approved: bool
    outbox_id: int


def _hhmm(ts: datetime) -> str:
    return ts.astimezone(BANGKOK).strftime("%H:%M")


def answer(question: str, as_of: datetime, trips: list[TripRisk], hours: int = 3) -> Answer:
    when = f"ณ {_hhmm(as_of)}"
    if not trips:
        text = f"{when} ไม่มีรถที่ตัดรอบภายใน {hours} ชั่วโมงข้างหน้า"
    elif trips[0]["waiting_sort"] == 0 and all(t["not_arrived"] == 0 for t in trips):
        text = f"{when} รถทุกคันที่ตัดรอบภายใน {hours} ชั่วโมงข้างหน้าคัดของครบแล้ว"
    else:
        top = trips[0]
        text = (
            f"{when} รถที่ยังมีของรอคัดมากที่สุดคือรถไป{top['hub_th']} ตัดรอบ {_hhmm(top['cutoff'])} "
            f"ยังรอคัด {top['waiting_sort']:,} จาก {top['promised']:,} ชิ้น"
        )
        if top["not_arrived"]:
            text += f" และยังไม่ถึงศูนย์อีก {top['not_arrived']:,} ชิ้น"
    evidence = [trucks_result(trips, hours)]
    return {
        "question": question,
        "as_of": as_of.astimezone(BANGKOK).isoformat(),
        "text": text,
        "trips": trips,
        "source": SOURCE,
        "model": None,
        "kind": "answer",
        "numbers": trace(text, evidence, as_of, trips[0]["trip_id"] if trips else None)[0],
    }


def draft_message(as_of: datetime, trips: list[TripRisk]) -> str | None:
    """The message to the sorting team, or None when nothing is waiting.

    TODO: decide when a truck is worth a message. Any waiting parcel counts for now.
    """
    if not trips or trips[0]["waiting_sort"] == 0:
        return None
    top = trips[0]
    return (
        f"ณ {_hhmm(as_of)} รถไป{top['hub_th']} ตัดรอบ {_hhmm(top['cutoff'])} "
        f"ยังรอคัด {top['waiting_sort']:,} ชิ้น ขอให้ทีมคัดเร่งของเที่ยวนี้"
    )


# shown instead of the model's own words, so a refused message cannot steer them
FIXED_REPLIES = {
    "refuse": "ขอไม่ทำตามคำขอนี้ ผู้ช่วยตอบได้เฉพาะเรื่องรถ พัสดุ และคนหน้างาน จากข้อมูลที่อ่านได้เท่านั้น",
    "out_of_scope": "คำถามนี้อยู่นอกข้อมูลที่ผู้ช่วยอ่านได้ ลองถามเรื่องรถที่เสี่ยง พัสดุที่รอ หรือคนหน้างาน",
}


def _model_answer(state: State, kind: str, text: str, numbers: list[Number], model_name: str) -> Answer:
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
    }


def _check(state: State, model_name: str) -> State:
    """Accept the model's reply, send it back once, or give up on it."""
    as_of = datetime.fromisoformat(state["as_of"])
    call = next(c for c in calls(state["messages"][-1]) if c["name"] == "reply")
    args = call.get("args", {})
    kind = args.get("kind")
    if kind in FIXED_REPLIES:
        answer = _model_answer(state, kind, FIXED_REPLIES[kind], [], model_name)
        return {"answer": answer, "draft": None, "verdict": "done"}
    text = str(args.get("text", ""))
    numbers, unknown = trace(text, state["evidence"], as_of, args.get("trip_id"))
    # an answer has to rest on at least one number from a table
    cited = any("kpi." in n["source"] for n in numbers)
    if kind != "answer" or unknown or not cited:
        if state.get("retried"):
            return {"verdict": "fallback"}
        error = {
            "error": f"not accepted. Numbers no tool gave for a truck you named: {unknown}. "
            "State at least one number from the data, copied exactly."
        }
        return {"messages": [responses([(call, error)])], "retried": True, "verdict": "retry"}
    # the named truck goes first, and only it can be the subject of a message
    trips = sorted(
        state.get("trips", []),
        key=lambda t: (t["trip_id"] != args.get("trip_id"), -t["waiting_sort"], t["cutoff"]),
    )
    named = [t for t in trips[:1] if t["trip_id"] == args.get("trip_id")]
    answer = _model_answer({**state, "trips": trips}, kind, text, numbers, model_name)
    return {"answer": answer, "draft": draft_message(as_of, named), "verdict": "done"}


def _after_model(state: State) -> str:
    asked = [c["name"] for c in calls(state["messages"][-1])]
    if asked == ["reply"]:
        return "check"
    used = sum(m.get("role") == "model" for m in state["messages"])
    return "tools" if asked and used < MAX_MODEL_CALLS else "lookup"


Lookup = Callable[[datetime, int, int], list[TripRisk]]
Staffing = Callable[[datetime], Floor]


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
    data = [trucks_result(trips, state["hours"]), floor_result(floor["queues"], floor["heads"])]
    when = as_of.astimezone(BANGKOK).strftime("%Y-%m-%d %H:%M")
    text = (
        f"Time of the question: {when}. Data: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n"
        f"Question: {state['question']}"
    )
    first: Message = {"role": "user", "parts": [{"text": text}]}
    return {
        "messages": [first, model([first])],
        "deadline": time.monotonic() + ANSWER_SECONDS,
        "trips": trips,
        "evidence": data,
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
            result = trucks_result(trips, hours)
            evidence.append(result)
        results.append((call, result))
    return {"messages": [responses(results)], "trips": list(seen.values()), "evidence": evidence}


def _after_check(state: State) -> str:
    if state["verdict"] == "done":
        return "approval" if state.get("draft") else END
    return "model" if state["verdict"] == "retry" else "lookup"


def _add_model_path(graph: StateGraph, model: Model, model_name: str, lookup: Lookup, staffing: Staffing) -> None:
    graph.add_node("model", lambda state: _ask_model(state, model, lookup, staffing))
    graph.add_node("tools", lambda state: _run_tools(state, lookup))
    graph.add_node("check", lambda state: _check(state, model_name))
    graph.add_conditional_edges("model", _after_model, ["tools", "check", "lookup"])
    graph.add_edge("tools", "model")
    graph.add_conditional_edges("check", _after_check, ["approval", "model", "lookup", END])


def _list_moves(moves: list[Move]) -> str:
    return " และ ".join(f"{ROLE_TH[m['from_role']]} → {ROLE_TH[m['to_role']]} {m['people']} คน" for m in moves)


def _describe_moves(moves: list[Move]) -> str:
    """ "ย้าย คัดมือ 1 คนไปป้อนสายพาน (เคลียร์ใน 1.4 → 0.9 ชม.)", grouped by where people go."""
    parts = []
    for target in dict.fromkeys(m["to_role"] for m in moves):
        into = [m for m in moves if m["to_role"] == target]
        givers = " และ ".join(f"{ROLE_TH[m['from_role']]} {m['people']} คน" for m in into)
        before = into[0]["hours_before"]
        was = "ไม่มีคนทำ" if before is None else f"{before} ชม."
        parts.append(f"ย้าย{givers}ไป{ROLE_TH[target]} (เวลาเคลียร์คิว {was} → {into[0]['hours_after']} ชม.)")
    return " ".join(parts)


def _compose_trucks(state: State) -> State:
    as_of = datetime.fromisoformat(state["as_of"])
    return {
        "answer": answer(state["question"], as_of, state["trips"], hours=state["hours"]),
        "draft": draft_message(as_of, state["trips"]),
    }


def _moves_text(when: str, moves: list[Move], behind: list[Behind]) -> str:
    if not moves and not behind:
        return f"{when} ไม่ต้องย้ายคน ทุกจุดเคลียร์คิวได้ในหนึ่งชั่วโมง (ยังไม่นับของที่กำลังจะมาถึง)"
    text = f"{when} แนะนำ: {_describe_moves(moves)}" if moves else f"{when} ไม่มีคำแนะนำย้ายคน"
    for stage in behind:
        need = "ไม่มีคนทำ" if stage["hours"] is None else f"ยังต้องใช้ {stage['hours']} ชม."
        full = " (สถานีเต็มแล้ว เพิ่มคนไม่ช่วย)" if stage["full"] else ""
        text += f" · {ROLE_TH[stage['role']]}{need}{full}"
    return f"{text} (ยังไม่นับของที่กำลังจะมาถึง)"


def _compose_moves(state: State) -> State:
    as_of = datetime.fromisoformat(state["as_of"])
    floor = state["floor"]
    queues, heads, confirmed = floor["queues"], floor["heads"], floor["confirmed"]
    when = f"ณ {_hhmm(as_of)}"
    moves: list[Move] = []
    if not heads:
        text = f"{when} ไม่มีข้อมูลคนเข้างาน จึงแนะนำการย้ายคนไม่ได้"
    else:
        moves = suggest_moves(queues, heads)
        text = _moves_text(when, moves, still_behind(queues, heads, moves))
    if confirmed:
        text += f" · นับการย้ายที่ยืนยันแล้ว: {_list_moves(confirmed)}"
    draft = f"{when} ขอให้{_describe_moves(moves)}" if moves else None
    result: MovesAnswer = {
        "as_of": as_of.astimezone(BANGKOK).isoformat(),
        "text": text,
        "moves": moves,
        "queues": queues,
        "heads": heads,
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
) -> CompiledStateGraph[State, Any, State, State]:
    """`lookup(as_of, hours, limit)` and `staffing` read the floor; `queue(thread_id, message, effect)`
    stores an approved message. `model` is (name, function), or None to answer from fixed queries."""

    def lookup_node(state: State) -> State:
        return {"trips": lookup(datetime.fromisoformat(state["as_of"]), state["hours"], 5)}

    def staffing_node(state: State) -> State:
        return {"floor": staffing(datetime.fromisoformat(state["as_of"]))}

    def queue_node(state: State, config: RunnableConfig) -> State:
        message = state["draft"]
        assert message is not None
        return {"outbox_id": queue(config["configurable"]["thread_id"], message, _effect(state))}

    graph = StateGraph(State)
    graph.add_node("lookup", lookup_node)
    graph.add_node("compose", _compose_trucks)
    graph.add_node("staffing", staffing_node)
    graph.add_node("suggest", _compose_moves)
    graph.add_node("approval", _approval)
    graph.add_node("queue", queue_node)
    question = "model" if model else "lookup"
    if model:
        _add_model_path(graph, model[1], model[0], lookup, staffing)
    graph.add_conditional_edges(
        START, lambda s: "staffing" if s.get("kind") == "moves" else question, ["staffing", question]
    )
    graph.add_edge("lookup", "compose")
    graph.add_edge("staffing", "suggest")
    for composed in ("compose", "suggest"):
        graph.add_conditional_edges(composed, lambda s: "approval" if s.get("draft") else END, ["approval", END])
    graph.add_conditional_edges("approval", lambda s: "queue" if s.get("approved") else END, ["queue", END])
    graph.add_edge("queue", END)
    return graph.compile(checkpointer=checkpointer)
