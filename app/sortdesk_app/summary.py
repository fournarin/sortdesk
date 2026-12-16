"""End-of-shift summary: parcels in and out, backlog, late trucks with causes, confirmed moves.

Every number is read from a `kpi` table with the same `as_of` rule as the agent tools, and
the text is built from those numbers without a model, so a number cannot drift from its table.
"""

from datetime import datetime, timedelta
from typing import Any

import psycopg
from typing_extensions import TypedDict

from . import tools
from .agent import BANGKOK, ROLE_TH
from .planner import Move, shift_end

LATE_AFTER_MIN = 10  # a truck leaving later than this after its planned time is late
CAUSE_WINDOW_H = 3  # the sorter is checked this long before the truck's cut-off (as in the 3 h look-ahead)
ROLES_TH = ROLE_TH | {"load": "ขึ้นรถ"}

FLOW_SQL = """
select
    count(*) filter (where arrived_at > %(start)s and arrived_at <= %(as_of)s)::int as received,
    count(*) filter (where departed_at > %(start)s and departed_at <= %(as_of)s)::int as dispatched,
    -- same 48 h window as the stage queues; older parcels without a departure are data gaps
    count(*) filter (
        where arrived_at <= %(as_of)s and arrived_at > %(as_of)s - interval '48 hours'
          and (departed_at is null or departed_at > %(as_of)s)
    )::int as backlog
from kpi.parcel_progress
"""

# Same sorted / waiting rule as tools.TRIPS_AT_RISK_SQL, taken at each truck's own cut-off.
LATE_SQL = """
select
    t.trip_id, t.hub_th, t.cutoff, t.planned_departure,
    case when t.departed_at <= %(as_of)s then t.departed_at end as departed_at,
    floor(extract(epoch from
        coalesce(case when t.departed_at <= %(as_of)s then t.departed_at end, %(as_of)s) - t.planned_departure
    ) / 60)::int as late_minutes,
    w.waiting_sort, w.not_arrived,
    o.down_minutes, o.slow_minutes
from kpi.truck t
cross join lateral (
    select
        count(*) filter (
            where pp.arrived_at <= t.cutoff and (
                case when pp.exception_at <= t.cutoff
                    then pp.sorted_at > pp.exception_at and pp.sorted_at <= t.cutoff
                    else pp.first_sorted_at <= t.cutoff
                end
            ) is not true
        )::int as waiting_sort,
        count(*) filter (where pp.arrived_at > t.cutoff)::int as not_arrived
    from kpi.parcel_progress pp
    where pp.promised_trip_id = t.trip_id
) w
cross join lateral (
    select
        coalesce(sum(m) filter (where state = 'down'), 0)::int as down_minutes,
        coalesce(sum(m) filter (where state = 'slow'), 0)::int as slow_minutes
    from (
        select state, floor(extract(epoch from
            least(end_ts, t.cutoff) - greatest(start_ts, t.cutoff - make_interval(hours => %(window)s))) / 60) as m
        from kpi.sorter_outage
        where start_ts < t.cutoff and end_ts > t.cutoff - make_interval(hours => %(window)s)
    ) x
) o
where t.planned_departure > %(start)s and t.planned_departure <= %(as_of)s
  and coalesce(case when t.departed_at <= %(as_of)s then t.departed_at end, %(as_of)s)
      > t.planned_departure + make_interval(mins => %(late_after)s)
order by t.planned_departure
"""

STAFF_GAP_SQL = """
select p.role, p.planned_heads, count(s.role)::int as present
from kpi.planned_staff p
left join kpi.staff_on_shift s on s.role = p.role and s.until_ts = p.until_ts and s.from_ts <= %(as_of)s
where p.until_ts = %(end)s
group by p.role, p.planned_heads
"""


class Cause(TypedDict):
    text: str
    source: str


class LateTruck(TypedDict):
    trip_id: int
    destination: str
    planned_departure: datetime
    departed_at: datetime | None
    late_minutes: int
    causes: list[Cause]


class Summary(TypedDict):
    shift_start: datetime
    shift_end: datetime
    as_of: datetime
    received: int
    dispatched: int
    backlog: int
    queues: dict[str, int]
    staffing_gaps: list[str]
    late_trucks: list[LateTruck]
    moves: list[Move]
    confirmations: int
    text: str
    sources: list[str]
    simulated: bool


def shift_period(as_of: datetime) -> tuple[datetime, datetime]:
    """The shift the lead is summarising: the one running at `as_of`, or the one that just ended at its end."""
    end = shift_end(as_of - timedelta(microseconds=1))
    return end - timedelta(hours=8), end


def _causes(row: dict[str, Any]) -> list[Cause]:
    causes: list[Cause] = []
    if row["down_minutes"] or row["slow_minutes"]:
        parts = [f"หยุด {row['down_minutes']} นาที" if row["down_minutes"] else ""]
        parts.append(f"ช้า {row['slow_minutes']} นาที" if row["slow_minutes"] else "")
        text = f"ซอร์เตอร์{' และ '.join(p for p in parts if p)}ใน {CAUSE_WINDOW_H} ชม.ก่อนตัดรอบ"
        causes.append({"text": text, "source": "kpi.sorter_outage"})
    if row["waiting_sort"]:
        text = f"ตอนตัดรอบยังมีพัสดุรอคัด {row['waiting_sort']:,} ชิ้น"
        causes.append({"text": text, "source": "kpi.parcel_progress"})
    if row["not_arrived"]:
        text = f"พัสดุที่รับปากไว้ยังมาไม่ถึงตอนตัดรอบ {row['not_arrived']:,} ชิ้น"
        causes.append({"text": text, "source": "kpi.parcel_progress"})
    return causes


def _staff_gaps(conn: psycopg.Connection[Any], end: datetime, as_of: datetime) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(STAFF_GAP_SQL, {"as_of": as_of, "end": end})
        rows: list[Any] = cur.fetchall()
    return [
        f"{ROLES_TH[r['role']]} {r['present']}/{r['planned_heads']} คน"
        for r in rows
        if r["present"] < r["planned_heads"]
    ]


def _late_trucks(conn: psycopg.Connection[Any], start: datetime, as_of: datetime) -> list[LateTruck]:
    params = {"start": start, "as_of": as_of, "late_after": LATE_AFTER_MIN, "window": CAUSE_WINDOW_H}
    with conn.cursor() as cur:
        cur.execute(LATE_SQL, params)
        rows: list[Any] = cur.fetchall()
    return [
        {
            "trip_id": r["trip_id"],
            "destination": r["hub_th"],
            "planned_departure": r["planned_departure"],
            "departed_at": r["departed_at"],
            "late_minutes": r["late_minutes"],
            "causes": _causes(r),
        }
        for r in rows
    ]


def _hhmm(ts: datetime) -> str:
    return ts.astimezone(BANGKOK).strftime("%H:%M")


def _truck_line(t: LateTruck) -> str:
    went = f"ออก {_hhmm(t['departed_at'])}" if t["departed_at"] else "ยังไม่ออก"
    why = "; ".join(c["text"] for c in t["causes"]) or "ข้อมูลที่มีไม่ได้บอกสาเหตุ"
    return f"- รถไป{t['destination']} ตามแผน {_hhmm(t['planned_departure'])} {went} ช้า {t['late_minutes']} นาที: {why}"


def _text(s: Summary, partial: bool) -> str:
    lines = [
        f"สรุปกะ {_hhmm(s['shift_start'])}–{_hhmm(s['shift_end'])}"
        + (f" (นับถึง {_hhmm(s['as_of'])} กะยังไม่จบ)" if partial else ""),
        f"เข้า {s['received']:,} ชิ้น ออก {s['dispatched']:,} ชิ้น ค้างในศูนย์ {s['backlog']:,} ชิ้น"
        f" (รอขนลง {s['queues']['unload']:,} รอป้อนสายพาน {s['queues']['induct']:,}"
        f" รอคัดมือ {s['queues']['manual_sort']:,})",
    ]
    if s["late_trucks"]:
        lines.append(f"รถออกช้าเกิน {LATE_AFTER_MIN} นาที {len(s['late_trucks'])} เที่ยว")
        lines += [_truck_line(t) for t in s["late_trucks"]]
    else:
        lines.append("ไม่มีรถออกช้า")
    if s["staffing_gaps"]:
        lines.append(f"คนน้อยกว่าแผนในกะนี้: {', '.join(s['staffing_gaps'])}")
    if s["moves"]:
        moves = " และ ".join(
            f"{ROLES_TH[m['from_role']]} → {ROLES_TH[m['to_role']]} {m['people']} คน" for m in s["moves"]
        )
        lines.append(f"ย้ายคนที่ยืนยันแล้ว {s['confirmations']} ครั้ง: {moves}")
    else:
        lines.append("ไม่มีการยืนยันย้ายคนในกะนี้")
    return "\n".join(lines)


def end_of_shift(conn: psycopg.Connection[Any], as_of: datetime) -> Summary:
    """The summary of the shift ending at, or running at, `as_of` (timezone-aware). Reads nothing after it."""
    start, end = shift_period(as_of)
    with conn.cursor() as cur:
        cur.execute(FLOW_SQL, {"start": start, "as_of": as_of})
        flow: Any = cur.fetchone()
    queues = tools.queues(conn, as_of)
    # one list per confirmation; the first instant of the next shift must not count its confirmations
    counted = tools.confirmed_moves(conn, as_of - timedelta(microseconds=1))
    gaps = _staff_gaps(conn, end, as_of)
    summary: Summary = {
        "shift_start": start,
        "shift_end": end,
        "as_of": as_of,
        "received": flow["received"],
        "dispatched": flow["dispatched"],
        "backlog": flow["backlog"],
        "queues": queues,
        "staffing_gaps": gaps,
        "late_trucks": _late_trucks(conn, start, as_of),
        "moves": [m for moves in counted for m in moves],
        "confirmations": len(counted),
        "text": "",
        "sources": [
            "kpi.parcel_progress",
            "kpi.truck",
            "kpi.sorter_outage",
            "kpi.planned_staff",
            "kpi.staff_on_shift",
            "kpi.confirmed_move",
        ],
        "simulated": True,
    }
    summary["text"] = _text(summary, partial=as_of < end)
    return summary
