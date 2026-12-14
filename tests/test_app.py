"""The path from the API to the answer, without a database."""

from datetime import datetime

import psycopg
import pytest
from fastapi.testclient import TestClient
from sortdesk_app import api, tools
from sortdesk_app.agent import BANGKOK, answer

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

    def fake_add(thread_id, message):
        seen.setdefault("queued", []).append(message)
        return len(seen["queued"])

    monkeypatch.setattr(api.db, "connect", lambda: FakeConn())
    monkeypatch.setattr(api.tools, "trips_at_risk", fake_trips)
    monkeypatch.setattr(api.outbox, "add", fake_add)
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
    assert r.status_code == 200
    assert "sortdesk" in r.text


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
    assert a["draft"].startswith("[ข้อมูลจำลอง]")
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
