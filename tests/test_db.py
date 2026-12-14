"""Checks against a loaded database. Skipped when PostgreSQL or the dbt models are not there.

    make data-small && make kpi && make test
"""

from datetime import timedelta

import psycopg
import pytest
from sortdesk_app import db, outbox, tools

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def conn():
    try:
        c = db.connect()
        with c.cursor() as cur:
            cur.execute("select 1 from kpi.parcel_progress limit 1")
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


@pytest.mark.parametrize("table", ["truth.incident", "ops.scan_event", "ref.dest_hub", "app.outbox"])
def test_agent_role_reads_only_the_kpi_schema(conn, table):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(f"select 1 from {table} limit 1")
    conn.rollback()


def test_agent_role_has_a_five_second_timeout(conn):
    assert conn.execute("show statement_timeout").fetchone()["statement_timeout"] == "5s"
    conn.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "create table kpi.should_not_exist (a int)",
        "create temporary table should_not_exist (a int)",
        "delete from kpi.truck",
        "insert into app.outbox (thread_id, channel, message) values ('x', 'line', 'x')",
    ],
)
def test_agent_role_cannot_write_even_outside_read_only_mode(conn, statement):
    conn.rollback()
    conn.execute("set transaction read write")  # the role could ask for this; privileges must still stop it
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)
    conn.rollback()


def test_outbox_role_can_only_use_the_outbox(conn):
    with outbox._connect() as writer:
        writer.execute("insert into app.outbox (thread_id, channel, message) values ('test-rollback', 'line', 'x')")
        writer.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            writer.execute("select 1 from kpi.truck limit 1")
        writer.rollback()
