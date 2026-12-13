import numpy as np
import pytest

from sortdesk_sim.engine import EV, simulate
from sortdesk_sim.scenario import Scenario, default_incidents


@pytest.fixture(scope="module")
def res():
    return simulate(Scenario(days=7, base_daily=30_000, incidents=default_incidents()))


def test_same_seed_same_data(res):
    again = simulate(Scenario(days=7, base_daily=30_000, incidents=default_incidents()))
    assert np.array_equal(res.tables["events"]["ts"], again.tables["events"]["ts"])


def test_events_in_order_per_parcel(res):
    ev = res.tables["events"]
    same = ev["parcel"][1:] == ev["parcel"][:-1]
    assert (ev["ts"][1:][same] >= ev["ts"][:-1][same]).all()


def test_nothing_after_the_period(res):
    assert res.tables["events"]["ts"].max() < 7 * 86400


def test_stage_order(res):
    d = res.tables["_debug"]
    out = d["has_out"] & (d["depart"] < 7 * 86400)
    assert (d["final"][out] < d["depart"][out]).all()
    assert (d["unload"][d["unload"] >= 0] >= d["arrive"][d["unload"] >= 0]).all()
    ind = d["induct"] >= 0
    assert (d["induct"][ind] > d["unload"][ind]).all()


def test_trucks_never_overloaded(res):
    for tr in res.tables["out_trips"]:
        assert tr.get("loaded", 0) <= tr["capacity"]
        if tr["cancelled"]:
            assert tr.get("loaded", 0) == 0


def test_every_parcel_scanned_on_arrival(res):
    ev = res.tables["events"]
    n = len(res.tables["parcels"]["trip"])
    arrive = ev["parcel"][ev["event"] == EV["arrive"]]
    assert len(np.unique(arrive)) == n


def test_quiet_day_mostly_on_time(res):
    d = res.tables["_debug"]
    day1 = (d["arrive"] // 86400) == 1  # 1 Dec: no incident
    assert d["missed"][day1].mean() < 0.05


def test_causes_only_for_missed_parcels(res):
    d = res.tables["_debug"]
    assert d["missed"][res.tables["causes"]["parcel"]].all()
