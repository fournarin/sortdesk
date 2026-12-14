"""Checks against a loaded database. Skipped when PostgreSQL or the dbt models are not there.

    make data-small && make kpi && make test
"""

from datetime import timedelta

import psycopg
import pytest
from sortdesk_app import db, tools

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def conn():
    try:
        c = db.connect()
        with c.cursor() as cur:
            cur.execute("select 1 from mart.parcel_progress limit 1")
    except psycopg.Error as exc:
        pytest.skip(f"no loaded database: {type(exc).__name__}")
    yield c
    c.close()


def test_counts_add_up(conn):
    first, last = tools.data_range(conn)
    as_of = first + (last - first) / 2
    trips = tools.trips_at_risk(conn, as_of, hours=6, limit=50)
    assert trips
    for t in trips:
        assert t["not_arrived"] + t["waiting_sort"] + t["sorted"] == t["promised"]
        assert as_of < t["cutoff"] <= as_of + timedelta(hours=6)


def test_worst_truck_comes_first(conn):
    first, last = tools.data_range(conn)
    trips = tools.trips_at_risk(conn, first + (last - first) / 2, hours=6, limit=50)
    waiting = [t["waiting_sort"] for t in trips]
    assert waiting == sorted(waiting, reverse=True)


def test_agent_role_cannot_see_the_answer_key(conn):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select 1 from truth.incident")
    conn.rollback()


def test_agent_role_cannot_write(conn):
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("create table mart.should_not_exist (a int)")
    conn.rollback()
