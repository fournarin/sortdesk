"""HTTP API and the one page that uses it. Run with `make app`."""

from datetime import datetime
from importlib.resources import files
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import db, tools
from .agent import BANGKOK, Answer, answer

app = FastAPI(title="sortdesk")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    as_of: datetime = Field(description="Bangkok time if no offset is given")
    hours: int = Field(default=3, ge=1, le=12)


def _local(ts: datetime) -> datetime:
    return ts.replace(tzinfo=BANGKOK) if ts.tzinfo is None else ts


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return files("sortdesk_app").joinpath("static/index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health() -> dict[str, Any]:
    try:
        with db.connect() as conn:
            first, last = tools.data_range(conn)
    except Exception as exc:  # the page shows this instead of a blank screen
        raise HTTPException(status_code=503, detail=f"database not reachable: {type(exc).__name__}") from exc
    return {"first_cutoff": first, "last_cutoff": last}


@app.post("/api/ask")
def ask(req: AskRequest) -> Answer:
    as_of = _local(req.as_of)
    with db.connect() as conn:
        trips = tools.trips_at_risk(conn, as_of, hours=req.hours)
    return answer(req.question, as_of, trips, hours=req.hours)
