"""Questions the agent can ask the database. Each one reads only data up to `as_of`."""

from datetime import datetime
from typing import Any, TypedDict

import psycopg

SOURCE = "mart.parcel_progress, ops.outbound_trip, ref.dest_hub"


class TripRisk(TypedDict):
    trip_id: int
    hub_en: str
    hub_th: str
    cutoff: datetime
    promised: int
    not_arrived: int
    waiting_sort: int
    sorted: int


TRIPS_AT_RISK_SQL = """
select
    t.trip_id,
    h.name_en as hub_en,
    h.name_th as hub_th,
    t.cutoff,
    count(pp.parcel_id)::int as promised,
    count(pp.parcel_id) filter (where pp.arrived_at > %(as_of)s)::int as not_arrived,
    count(pp.parcel_id) filter (
        where pp.arrived_at <= %(as_of)s and (pp.sorted_at is null or pp.sorted_at > %(as_of)s)
    )::int as waiting_sort,
    count(pp.parcel_id) filter (where pp.sorted_at <= %(as_of)s)::int as sorted
from ops.outbound_trip t
join ref.dest_hub h on h.hub_id = t.dest_hub_id
left join mart.parcel_progress pp on pp.promised_trip_id = t.trip_id
where t.cutoff > %(as_of)s
  and t.cutoff <= %(as_of)s + make_interval(hours => %(hours)s)
group by t.trip_id, h.name_en, h.name_th, t.cutoff
order by waiting_sort desc, t.cutoff
limit %(limit)s
"""


def trips_at_risk(conn: psycopg.Connection[Any], as_of: datetime, hours: int = 3, limit: int = 5) -> list[TripRisk]:
    """Trucks whose cut-off is within `hours` of `as_of`, most parcels still waiting to be sorted first.

    `as_of` must be timezone-aware. Nothing after `as_of` is used, so the answer is
    what a shift lead could have known at that moment. Known gap: parcels that already
    missed an earlier truck and roll over to this one are not counted yet.
    """
    if as_of.tzinfo is None:
        raise ValueError("as_of needs a time zone")
    with conn.cursor() as cur:
        cur.execute(TRIPS_AT_RISK_SQL, {"as_of": as_of, "hours": hours, "limit": limit})
        return list(cur.fetchall())  # type: ignore[arg-type]


def data_range(conn: psycopg.Connection[Any]) -> tuple[datetime, datetime]:
    """First and last truck cut-off in the data."""
    with conn.cursor() as cur:
        cur.execute("select min(cutoff) as first, max(cutoff) as last from ops.outbound_trip")
        row: Any = cur.fetchone()
        return row["first"], row["last"]
