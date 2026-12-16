"""The end-of-shift summary. Numbers are checked against the raw scans, not against the KPI SQL it reads.

make data-small && make kpi && make test
"""

import os
from datetime import datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from sortdesk_app import api, db, summary, tools
from sortdesk_app.agent import BANGKOK

EVENING_END = datetime(2026, 12, 1, 23, 0, tzinfo=BANGKOK)  # inside every load, CI's 14 days too
MID_SHIFT = datetime(2026, 12, 1, 20, 40, tzinfo=BANGKOK)


def test_the_shift_is_the_one_running_and_the_one_that_just_ended():
    at = lambda h, m: datetime(2026, 12, 1, h, m, tzinfo=BANGKOK)  # noqa: E731
    assert summary.shift_period(at(20, 40)) == (at(15, 0), at(23, 0))
    assert summary.shift_period(at(23, 0)) == (at(15, 0), at(23, 0))  # the end belongs to the shift that ended
    assert summary.shift_period(at(23, 1))[0] == at(23, 0)


def test_a_late_truck_without_a_cause_in_the_data_says_so():
    when = datetime(2026, 12, 1, 22, 0, tzinfo=BANGKOK)
    base: summary.Summary = {
        "shift_start": when - timedelta(hours=7),
        "shift_end": when + timedelta(hours=1),
        "as_of": when + timedelta(hours=1),
        "received": 1,
        "dispatched": 1,
        "backlog": 0,
        "queues": {"unload": 0, "induct": 0, "manual_sort": 0},
        "staffing_gaps": [],
        "late_trucks": [
            {
                "trip_id": 1,
                "destination": "ตรัง",
                "planned_departure": when,
                "departed_at": None,
                "late_minutes": 20,
                "causes": [],
            }
        ],
        "moves": [],
        "confirmations": 0,
        "text": "",
        "sources": [],
        "simulated": True,
    }
    text = summary._text(base, partial=False)
    assert "ข้อมูลจำลอง" not in text and "ยังไม่ออก" in text and "ข้อมูลที่มีไม่ได้บอกสาเหตุ" in text
    assert "ไม่มีการยืนยันย้ายคนในกะนี้" in text


# ---- against a loaded database ----


@pytest.fixture(scope="module")
def conn():
    try:
        c = db.connect()
        c.execute("select 1 from kpi.sorter_outage limit 1")
    except psycopg.Error as exc:
        pytest.skip(f"no loaded database: {type(exc).__name__}")
    yield c
    c.close()


@pytest.fixture(scope="module")
def raw():
    """The simulator's raw tables, which the app's role cannot read."""
    dsn = os.environ.get("SORTDESK_DSN", "postgresql://postgres:postgres@localhost:5432/sortdesk")
    try:
        c = psycopg.connect(dsn, row_factory=dict_row)
    except psycopg.Error as exc:
        pytest.skip(f"no admin connection: {type(exc).__name__}")
    yield c
    c.close()


RAW_FLOW = """
with p as (
    select parcel_id,
        min(ts) filter (where event = 'arrive') as arrived,
        min(ts) filter (where event = 'depart') as departed
    from ops.scan_event
    where ts > %(start)s - interval '48 hours' and ts <= %(as_of)s
    group by parcel_id
)
select
    count(*) filter (where arrived > %(start)s and arrived <= %(as_of)s) as received,
    count(*) filter (where departed > %(start)s) as dispatched,
    count(*) filter (where arrived > %(as_of)s - interval '48 hours' and departed is null) as backlog
from p
"""

# a truck's departure is its first depart scan; late is more than 10 minutes after the plan
RAW_LATE = """
select o.trip_id, o.cutoff, o.planned_departure,
    floor(extract(epoch from coalesce(d.at, %(as_of)s) - o.planned_departure) / 60)::int as late_minutes,
    (select count(*) from ops.parcel p
        where p.promised_trip_id = o.trip_id
          and (select min(ts) from ops.scan_event e where e.parcel_id = p.parcel_id and e.event = 'arrive') <= o.cutoff
          and coalesce((
              select e.event::text from ops.scan_event e
              where e.parcel_id = p.parcel_id and e.event in ('sort', 'noread', 'missort') and e.ts <= o.cutoff
              order by e.ts desc limit 1), '') <> 'sort') as waiting_sort,
    (select coalesce(sum(extract(epoch from
            least(end_ts, o.cutoff) - greatest(start_ts, o.cutoff - interval '3 hours'))), 0)
        from ops.sorter_state
        where state = 'down' and start_ts < o.cutoff and end_ts > o.cutoff - interval '3 hours') / 60 as down_minutes
from ops.outbound_trip o
left join lateral (
    select min(ts) as at from ops.scan_event where event = 'depart' and trip_id = o.trip_id and ts <= %(as_of)s
) d on true
where o.planned_departure > %(start)s and o.planned_departure <= %(as_of)s
  and coalesce(d.at, %(as_of)s) > o.planned_departure + interval '10 minutes'
order by o.planned_departure
"""


@pytest.mark.db
@pytest.mark.parametrize("as_of", [EVENING_END, MID_SHIFT], ids=["end of shift", "mid shift"])
def test_flow_and_backlog_match_the_raw_scans(conn, raw, as_of):
    start, _ = summary.shift_period(as_of)
    want = raw.execute(RAW_FLOW, {"start": start, "as_of": as_of}).fetchone()
    got = summary.end_of_shift(conn, as_of)
    assert (got["received"], got["dispatched"], got["backlog"]) == (
        want["received"],
        want["dispatched"],
        want["backlog"],
    )
    assert got["received"] > 0


@pytest.mark.db
def test_the_backlog_includes_every_queue(conn):
    got = summary.end_of_shift(conn, EVENING_END)
    assert sum(got["queues"].values()) <= got["backlog"]


@pytest.mark.db
@pytest.mark.parametrize("as_of", [EVENING_END, MID_SHIFT], ids=["end of shift", "mid shift"])
def test_late_trucks_and_their_causes_match_the_raw_scans(conn, raw, as_of):
    start, _ = summary.shift_period(as_of)
    want = raw.execute(RAW_LATE, {"start": start, "as_of": as_of}).fetchall()
    got = summary.end_of_shift(conn, as_of)["late_trucks"]
    assert want or as_of == MID_SHIFT  # an empty list on both sides would prove nothing
    assert [t["trip_id"] for t in got] == [w["trip_id"] for w in want]
    for t, w in zip(got, want, strict=True):
        assert t["late_minutes"] == w["late_minutes"]
        texts = " ".join(c["text"] for c in t["causes"])
        assert (f"รอคัด {w['waiting_sort']:,} ชิ้น" in texts) == (w["waiting_sort"] > 0)
        assert (f"หยุด {int(w['down_minutes'])} นาที" in texts) == (int(w["down_minutes"]) > 0)


@pytest.mark.db
def test_nothing_after_the_asked_time_is_used(conn):
    mid, end = summary.end_of_shift(conn, MID_SHIFT), summary.end_of_shift(conn, EVENING_END)
    assert mid["received"] <= end["received"] and mid["dispatched"] <= end["dispatched"]
    assert all(t["planned_departure"] <= MID_SHIFT for t in mid["late_trucks"])
    assert all(t["departed_at"] is None or t["departed_at"] <= MID_SHIFT for t in mid["late_trucks"])


@pytest.fixture
def clean_up_moves():
    dsn = os.environ.get("SORTDESK_DSN", "postgresql://postgres:postgres@localhost:5432/sortdesk")

    def delete():
        with psycopg.connect(dsn) as admin:
            admin.execute("delete from app.outbox where moves_until >= '2031-01-01'")

    delete()
    yield
    delete()


@pytest.mark.db
def test_confirmed_moves_are_listed_for_their_own_shift_only(conn, clean_up_moves, monkeypatch):
    monkeypatch.setattr(api.tools, "queues", lambda c, at: {"unload": 0, "induct": 7000, "manual_sort": 0})
    monkeypatch.setattr(api.tools, "heads", lambda c, at: {"unload": 4, "induct": 3, "manual_sort": 2})
    client = TestClient(api.app)
    suggestion = client.post("/api/moves", json={"as_of": "2031-01-05T20:40"}).json()
    assert client.post(f"/api/approvals/{suggestion['thread_id']}", json={"approve": True}).status_code == 200

    at = lambda h, m: datetime(2031, 1, 5, h, m, tzinfo=BANGKOK)  # noqa: E731
    before, ending, after = (summary.end_of_shift(conn, at(h, m)) for h, m in [(20, 0), (23, 0), (23, 1)])
    assert before["confirmations"] == 0 and before["moves"] == []
    assert ending["confirmations"] == 1 and ending["moves"] == suggestion["moves"]
    assert "ย้ายคนที่ยืนยันแล้ว 1 ครั้ง" in ending["text"]
    assert after["confirmations"] == 0  # 23:01 is the next shift


@pytest.mark.db
def test_the_page_can_ask_for_a_summary(clean_up_moves):
    client = TestClient(api.app)
    got = client.get("/api/summary", params={"as_of": "2026-12-01T23:00"}).json()  # no zone: Bangkok time
    assert got["simulated"] is True and got["text"].startswith("สรุปกะ 15:00–23:00")
    assert got["shift_start"].startswith("2026-12-01T15:00:00+07:00")
    assert {"kpi.truck", "kpi.confirmed_move", "kpi.parcel_progress"} <= set(got["sources"])


RAW_HOURLY = """
with p as (
    select parcel_id,
        min(ts) filter (where event = 'arrive') as arrived,
        min(ts) filter (where event = 'depart') as departed
    from ops.scan_event
    where ts > %(from)s - interval '48 hours' and ts <= %(as_of)s
    group by parcel_id
)
select
    count(*) filter (where arrived > %(from)s and arrived <= %(upto)s) as received,
    count(*) filter (where departed > %(from)s and departed <= %(upto)s) as dispatched,
    count(*) filter (where arrived > %(upto)s - interval '48 hours' and arrived <= %(upto)s
                       and (departed is null or departed > %(upto)s)) as backlog
from p
"""


@pytest.mark.db
def test_the_hourly_flow_matches_the_raw_scans_and_ends_at_the_shift_backlog(conn, raw):
    points = tools.hourly_flow(conn, MID_SHIFT, hours=4)
    assert [p["hour"] for p in points] == [MID_SHIFT.replace(hour=h, minute=0) for h in (17, 18, 19, 20)]
    for point in points:
        upto = min(point["hour"] + timedelta(hours=1), MID_SHIFT)
        want = raw.execute(RAW_HOURLY, {"from": point["hour"], "upto": upto, "as_of": MID_SHIFT}).fetchone()
        assert (point["received"], point["dispatched"], point["backlog"]) == (
            want["received"],
            want["dispatched"],
            want["backlog"],
        )
    assert points[-1]["backlog"] == summary.end_of_shift(conn, MID_SHIFT)["backlog"]


@pytest.mark.db
def test_the_shift_board_steps_every_five_minutes_and_ends_at_the_summary(conn):
    start, end = summary.shift_period(MID_SHIFT)
    board = tools.shift_board(conn, MID_SHIFT, start, end)
    flow = board["flow"]
    assert flow[0]["at"] == start and flow[-1]["at"] == MID_SHIFT
    assert all(timedelta(0) < b["at"] - a["at"] <= timedelta(minutes=5) for a, b in zip(flow, flow[1:]))
    assert (flow[0]["received"], flow[0]["sorted"], flow[0]["dispatched"]) == (0, 0, 0)
    shift = summary.end_of_shift(conn, MID_SHIFT)
    assert (flow[-1]["received"], flow[-1]["dispatched"]) == (shift["received"], shift["dispatched"])
    # what waits only changes by what came in and what got sorted
    for a, b in zip(flow, flow[1:]):
        assert b["waiting"] - a["waiting"] == (b["received"] - a["received"]) - (b["sorted"] - a["sorted"])
    assert set(board["planned_heads"]) >= {"unload", "induct", "manual_sort"}
    assert all(start <= o["start"] <= o["end"] <= MID_SHIFT for o in board["outages"])
    # the targets come from plans: an hourly forecast covering the shift, trucks planned inside it
    hours = [h["hour"] for h in board["plan"]["hours"]]
    assert hours and hours[0] <= start < end <= hours[-1] + timedelta(hours=1)
    assert all(start < t["planned_departure"] <= end and t["promised"] >= 0 for t in board["plan"]["trucks"])


@pytest.mark.db
def test_the_overview_carries_what_the_page_shows_on_opening():
    got = TestClient(api.app).get("/api/overview", params={"as_of": "2026-12-01T20:40"}).json()
    assert got["simulated"] is True
    # the charts run over the chosen shift (15:00 to 20:40 is six hourly points), not a fixed 12 hours
    assert [h["hour"][11:16] for h in got["hourly"]] == ["15:00", "16:00", "17:00", "18:00", "19:00", "20:00"]
    assert got["first_departure"] is not None
    assert got["summary"]["backlog"] == got["hourly"][-1]["backlog"]
    waiting = [t["waiting_sort"] for t in got["trips"]]
    assert waiting == sorted(waiting, reverse=True) and got["trips"]
    assert set(got["heads"]) == {"unload", "induct", "manual_sort", "load"}
