"""Approved outgoing messages. Uses its own role: the agent's role cannot write.

Nothing is delivered to LINE yet. TODO: a sender (n8n -> LINE) that picks up rows
with `sent_at is null`. It must only ever send what is in this table.
"""

import os
from typing import Any

import psycopg
from psycopg.rows import dict_row

DEFAULT_DSN = "postgresql://outbox_writer:outbox_writer@localhost:5432/sortdesk"


def _connect() -> psycopg.Connection[dict[str, Any]]:
    return psycopg.Connection.connect(os.environ.get("OUTBOX_DSN", DEFAULT_DSN), row_factory=dict_row)


def add(thread_id: str, message: str, channel: str = "line") -> int:
    """Queue one message. Queuing the same approval twice keeps the first row."""
    with _connect() as conn:
        row = conn.execute(
            "insert into app.outbox (thread_id, channel, message) values (%s, %s, %s) "
            "on conflict (thread_id) do nothing returning outbox_id",
            (thread_id, channel, message),
        ).fetchone()
        if row is None:
            row = conn.execute("select outbox_id from app.outbox where thread_id = %s", (thread_id,)).fetchone()
        assert row is not None
        return int(row["outbox_id"])


def recent(limit: int = 10) -> list[dict[str, Any]]:
    with _connect() as conn:
        return conn.execute(
            "select outbox_id, channel, message, approved_at, sent_at from app.outbox "
            "order by outbox_id desc limit %s",
            (limit,),
        ).fetchall()
