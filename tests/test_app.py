"""The path from the API to the answer, without a database."""

from datetime import datetime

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

    monkeypatch.setattr(api.db, "connect", lambda: FakeConn())
    monkeypatch.setattr(api.tools, "trips_at_risk", fake_trips)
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
