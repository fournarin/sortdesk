"""Connections for the app. The app only ever uses the read-only agent role."""

import os
from typing import Any

import psycopg
from psycopg.rows import dict_row

DEFAULT_DSN = "postgresql://agent_ro:agent_ro@localhost:5432/sortdesk"


def agent_dsn() -> str:
    return os.environ.get("AGENT_DSN", DEFAULT_DSN)


def connect() -> psycopg.Connection[dict[str, Any]]:
    return psycopg.Connection.connect(agent_dsn(), row_factory=dict_row)
