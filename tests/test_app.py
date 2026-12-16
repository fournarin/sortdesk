"""The path from the API to the answer, without a database."""

from datetime import datetime

import psycopg
import pytest
from fastapi.testclient import TestClient
from sortdesk_app import api, outbox, tools
from sortdesk_app.agent import BANGKOK, answer, build_graph
from sortdesk_app.assistant import ModelError
from sortdesk_app.planner import Move

AS_OF = datetime(2026, 12, 13, 20, 40, tzinfo=BANGKOK)
TRIP: tools.TripRisk = {
    "trip_id": 7,
    "hub_en": "Chiang Mai",
    "hub_th": "เชียงใหม่",
    "cutoff": datetime(2026, 12, 13, 21, 5, tzinfo=BANGKOK),
    "promised": 1940,
    "not_arrived": 120,
    "waiting_sort": 812,
    "sorted": 1008,
}


def test_answer_names_the_worst_truck_with_its_numbers():
    a = answer("รถคันไหนจะไม่ทัน", AS_OF, [TRIP])
    assert "เชียงใหม่" in a["text"]
    assert "21:05" in a["text"]
    assert "812" in a["text"] and "1,940" in a["text"]
    assert "120" in a["text"]
    assert a["source"] == tools.SOURCE
    assert a["model"] is None


def test_answer_says_so_when_everything_is_sorted():
    done = {**TRIP, "waiting_sort": 0, "not_arrived": 0, "sorted": 1940}
    a = answer("?", AS_OF, [done])
    assert "ครบแล้ว" in a["text"]


def test_answer_when_no_truck_is_due():
    a = answer("?", AS_OF, [], hours=3)
    assert "ไม่มีรถ" in a["text"]
    assert a["trips"] == []


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def client(monkeypatch):
    seen = {}

    def fake_trips(conn, as_of, hours=3, limit=5):
        seen["as_of"] = as_of
        return [TRIP]

    def fake_add(thread_id, message, effect=None):
        seen.setdefault("effects", []).append(effect)
        seen.setdefault("queued", []).append(message)
        return len(seen["queued"])

    monkeypatch.setattr(api.db, "connect", lambda: FakeConn())
    monkeypatch.setattr(api.tools, "trips_at_risk", fake_trips)
    monkeypatch.setattr(api.outbox, "add", fake_add)
    monkeypatch.setattr(api.tools, "confirmed_moves", lambda conn, as_of: [])
    c = TestClient(api.app)
    c.seen = seen
    return c


def test_ask_treats_a_time_without_offset_as_bangkok(client):
    r = client.post("/api/ask", json={"question": "รถคันไหนจะไม่ทัน", "as_of": "2026-12-13T20:40"})
    assert r.status_code == 200
    assert client.seen["as_of"] == AS_OF
    assert r.json()["trips"][0]["hub_th"] == "เชียงใหม่"


def test_ask_rejects_an_empty_question(client):
    r = client.post("/api/ask", json={"question": "", "as_of": "2026-12-13T20:40"})
    assert r.status_code == 422


def test_page_is_served(client):
    r = client.get("/")
    if api.WEB_DIR.is_dir():
        assert r.status_code == 200 and "sortdesk" in r.text
    else:  # the page is built by `make web`; the API says so instead of a blank screen
        assert r.status_code == 503 and "make web" in r.text


def test_tool_refuses_a_time_without_zone():
    with pytest.raises(ValueError):
        tools.trips_at_risk(None, datetime(2026, 12, 13, 20, 40))  # type: ignore[arg-type]


def ask(client):
    return client.post("/api/ask", json={"question": "?", "as_of": "2026-12-13T20:40"}).json()


def decide(client, thread_id, approve):
    return client.post(f"/api/approvals/{thread_id}", json={"approve": approve})


def test_asking_queues_nothing_and_offers_a_draft(client):
    a = ask(client)
    assert a["simulated"] is True
    assert a["draft"].startswith("ณ ")
    assert "812" in a["draft"]
    assert "queued" not in client.seen


def test_approval_queues_the_draft_once(client):
    a = ask(client)
    r = decide(client, a["thread_id"], True)
    assert r.json() == {"status": "approved", "outbox_id": 1}
    assert client.seen["queued"] == [a["draft"]]
    assert decide(client, a["thread_id"], True).status_code == 404
    assert len(client.seen["queued"]) == 1


def test_rejection_queues_nothing_and_cannot_be_reversed(client):
    a = ask(client)
    assert decide(client, a["thread_id"], False).json()["status"] == "rejected"
    assert decide(client, a["thread_id"], True).status_code == 404
    assert "queued" not in client.seen


def test_approval_needs_a_real_boolean(client):
    a = ask(client)
    assert decide(client, a["thread_id"], "yes").status_code == 422
    assert "queued" not in client.seen


def test_unknown_approval_is_refused(client):
    assert decide(client, "nope", True).status_code == 404


def test_no_draft_and_no_pause_when_nothing_is_waiting(client, monkeypatch):
    done = {**TRIP, "waiting_sort": 0, "not_arrived": 0, "sorted": 1940}
    monkeypatch.setattr(api.tools, "trips_at_risk", lambda *args, **kwargs: [done])
    a = ask(client)
    assert a["draft"] is None
    assert decide(client, a["thread_id"], True).status_code == 404


def test_a_database_error_is_reported_not_crashed(client, monkeypatch):
    def fail(*args, **kwargs):
        raise psycopg.errors.QueryCanceled("statement timeout")

    monkeypatch.setattr(api.tools, "trips_at_risk", fail)
    r = client.post("/api/ask", json={"question": "?", "as_of": "2026-12-13T20:40"})
    assert r.status_code == 503
    assert "QueryCanceled" in r.json()["detail"]


def suggest(client, monkeypatch, queues):
    monkeypatch.setattr(api.tools, "queues", lambda conn, as_of: queues)
    monkeypatch.setattr(api.tools, "heads", lambda conn, as_of: {"unload": 4, "induct": 3, "manual_sort": 2})
    return client.post("/api/moves", json={"as_of": "2026-12-13T20:40"}).json()


BEHIND = {"unload": 0, "induct": 7000, "manual_sort": 0}


def test_a_suggested_move_waits_for_the_lead(client, monkeypatch):
    s = suggest(client, monkeypatch, BEHIND)
    assert s["queues"] == BEHIND and s["heads"]["induct"] == 3
    assert "ข้อมูลจำลอง" not in s["draft"]
    assert "คัดมือ 1 คน" in s["draft"] and "ป้อนสายพาน" in s["draft"]
    assert "queued" not in client.seen


def test_a_confirmed_move_is_queued_and_a_rejected_one_is_not(client, monkeypatch):
    rejected = suggest(client, monkeypatch, BEHIND)
    decide(client, rejected["thread_id"], False)
    assert "queued" not in client.seen
    confirmed = suggest(client, monkeypatch, BEHIND)
    assert decide(client, confirmed["thread_id"], True).json()["status"] == "approved"
    assert client.seen["queued"] == [confirmed["draft"]]


def test_no_draft_when_there_is_nobody_to_move(client, monkeypatch):
    s = suggest(client, monkeypatch, {"unload": 0, "induct": 0, "manual_sort": 0})
    assert s["moves"] == [] and s["draft"] is None
    assert "ไม่ต้องย้ายคน" in s["text"]
    assert decide(client, s["thread_id"], True).status_code == 404


def test_a_stage_that_stays_behind_is_named(client, monkeypatch):
    s = suggest(client, monkeypatch, {"unload": 31000, "induct": 0, "manual_sort": 0})
    assert "ขนลงยังต้องใช้" in s["text"]


def test_a_time_without_staff_data_is_not_called_fine(client, monkeypatch):
    monkeypatch.setattr(api.tools, "queues", lambda conn, as_of: {"unload": 0, "induct": 0, "manual_sort": 0})
    monkeypatch.setattr(api.tools, "heads", lambda conn, as_of: {})
    s = client.post("/api/moves", json={"as_of": "2027-03-01T20:40"}).json()
    assert "ไม่มีข้อมูล" in s["text"] and s["draft"] is None


SHIFT_END = datetime(2026, 12, 13, 23, 0, tzinfo=BANGKOK)
ONE_MOVE: Move = {
    "from_role": "manual_sort",
    "to_role": "induct",
    "people": 1,
    "hours_before": 1.4,
    "hours_after": 1.0,
}


def test_a_confirmed_move_counts_in_the_heads(client, monkeypatch):
    monkeypatch.setattr(api.tools, "confirmed_moves", lambda conn, as_of: [[ONE_MOVE]])
    s = suggest(client, monkeypatch, BEHIND)
    assert s["heads"] == {"unload": 4, "induct": 4, "manual_sort": 1}
    assert "นับการย้ายที่ยืนยันแล้ว: คัดมือ → ป้อนสายพาน 1 คน" in s["text"]


def test_the_effect_of_a_confirmed_move_lasts_to_the_end_of_its_shift(client, monkeypatch):
    s = suggest(client, monkeypatch, BEHIND)
    decide(client, s["thread_id"], True)
    assert client.seen["effects"] == [
        {"moves": s["moves"], "since": AS_OF.isoformat(), "until": SHIFT_END.isoformat(), "seen": 0}
    ]


def test_a_stale_suggestion_cannot_be_confirmed(client, monkeypatch):
    s = suggest(client, monkeypatch, BEHIND)

    def refuse(*args):
        raise outbox.Stale

    monkeypatch.setattr(api.outbox, "add", refuse)
    r = decide(client, s["thread_id"], True)
    assert r.status_code == 409
    assert "คำแนะนำนี้ไม่ได้นับ" in r.json()["detail"]
    assert decide(client, s["thread_id"], True).status_code == 404


def test_a_model_that_cannot_be_reached_still_gets_an_answer_from_the_data(client, monkeypatch):
    def quota(*args, **kwargs):
        raise ModelError("429 RESOURCE_EXHAUSTED")

    floor = {"queues": {}, "heads": {}, "confirmed": [], "seen": 0}
    monkeypatch.setattr(
        api, "graph", build_graph(api._lookup, lambda at: floor, api._queue, api._checkpoints, ("m", quota))
    )
    a = ask(client)
    assert a["model"] is None and "812" in a["text"] and api.NO_MODEL_NOTE in a["text"]
