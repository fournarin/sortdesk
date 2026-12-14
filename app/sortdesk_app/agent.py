"""The shift lead's assistant, as a LangGraph graph (ADR-003).

    lookup -> compose -> (nothing to send) end
                      -> approval (waits for the lead) -> rejected: end
                                                       -> approved: queue -> end

There is no language model yet: `compose` builds the answer from one query. The
only way to reach `queue` is through the interrupt in `approval`.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from .tools import SOURCE, TripRisk

BANGKOK = ZoneInfo("Asia/Bangkok")
SIMULATED_TAG = "[ข้อมูลจำลอง]"


class Answer(TypedDict):
    question: str
    as_of: str
    text: str
    trips: list[TripRisk]
    source: str
    model: str | None


class State(TypedDict, total=False):
    question: str
    as_of: str
    hours: int
    trips: list[TripRisk]
    answer: Answer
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
    return {
        "question": question,
        "as_of": as_of.astimezone(BANGKOK).isoformat(),
        "text": text,
        "trips": trips,
        "source": SOURCE,
        "model": None,
    }


def draft_message(as_of: datetime, trips: list[TripRisk]) -> str | None:
    """The message to the sorting team, or None when nothing is waiting.

    TODO: decide when a truck is worth a message. Any waiting parcel counts for now.
    """
    if not trips or trips[0]["waiting_sort"] == 0:
        return None
    top = trips[0]
    return (
        f"{SIMULATED_TAG} ณ {_hhmm(as_of)} รถไป{top['hub_th']} ตัดรอบ {_hhmm(top['cutoff'])} "
        f"ยังรอคัด {top['waiting_sort']:,} ชิ้น ขอให้ทีมคัดเร่งของเที่ยวนี้"
    )


def build_graph(
    lookup: Callable[[datetime, int], list[TripRisk]],
    queue: Callable[[str, str], int],
    checkpointer: BaseCheckpointSaver[Any],
) -> CompiledStateGraph[State, Any, State, State]:
    """`lookup(as_of, hours)` reads the KPIs; `queue(thread_id, message)` stores an approved message."""

    def lookup_node(state: State) -> State:
        return {"trips": lookup(datetime.fromisoformat(state["as_of"]), state["hours"])}

    def compose_node(state: State) -> State:
        as_of = datetime.fromisoformat(state["as_of"])
        return {
            "answer": answer(state["question"], as_of, state["trips"], hours=state["hours"]),
            "draft": draft_message(as_of, state["trips"]),
        }

    def approval_node(state: State) -> State:
        # The graph stops here. This node runs again on resume, so it must not do anything else.
        decision = interrupt({"message": state["draft"]})
        return {"approved": decision is True}

    def queue_node(state: State, config: RunnableConfig) -> State:
        message = state["draft"]
        assert message is not None
        return {"outbox_id": queue(config["configurable"]["thread_id"], message)}

    graph = StateGraph(State)
    graph.add_node("lookup", lookup_node)
    graph.add_node("compose", compose_node)
    graph.add_node("approval", approval_node)
    graph.add_node("queue", queue_node)
    graph.add_edge(START, "lookup")
    graph.add_edge("lookup", "compose")
    graph.add_conditional_edges("compose", lambda s: "approval" if s.get("draft") else END, ["approval", END])
    graph.add_conditional_edges("approval", lambda s: "queue" if s.get("approved") else END, ["queue", END])
    graph.add_edge("queue", END)
    return graph.compile(checkpointer=checkpointer)
