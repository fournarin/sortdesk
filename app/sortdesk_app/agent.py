"""The shift lead's assistant.

For now there is no language model: the answer is built from one database query
so the path from data to screen can be tested. The LangGraph agent (ADR-003)
replaces `answer` and keeps the same return shape.
"""

from datetime import datetime
from typing import TypedDict
from zoneinfo import ZoneInfo

from .tools import SOURCE, TripRisk

BANGKOK = ZoneInfo("Asia/Bangkok")


class Answer(TypedDict):
    question: str
    as_of: str
    text: str
    trips: list[TripRisk]
    source: str
    model: str | None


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
