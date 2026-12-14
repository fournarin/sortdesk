"""Questions the agent can ask the database. Each one reads only data up to `as_of`."""

from datetime import datetime
from typing import Any

import psycopg
from typing_extensions import TypedDict

SOURCE = "kpi.parcel_progress, kpi.truck"


class TripRisk(TypedDict):
    trip_id: int
    hub_en: str
    hub_th: str
    cutoff: datetime
    promised: int
    not_arrived: int
    waiting_sort: int
    sorted: int


# TODO(Narinthon): PLACEHOLDER KPI SQL, to be rewritten together with the dbt models.
TRIPS_AT_RISK_SQL = """
select
    t.trip_id,
    t.hub_en,
    t.hub_th,
    t.cutoff,
    count(pp.parcel_id)::int as promised,
    count(pp.parcel_id) filter (where pp.arrived_at > %(as_of)s)::int as not_arrived,
    count(pp.parcel_id) filter (
        where pp.arrived_at <= %(as_of)s and (pp.sorted_at is null or pp.sorted_at > %(as_of)s)
    )::int as waiting_sort,
    count(pp.parcel_id) filter (where pp.sorted_at <= %(as_of)s)::int as sorted
from kpi.truck t
left join kpi.parcel_progress pp on pp.promised_trip_id = t.trip_id
where t.cutoff > %(as_of)s
  and t.cutoff <= %(as_of)s + make_interval(hours => %(hours)s)
group by t.trip_id, t.hub_en, t.hub_th, t.cutoff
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
        cur.execute("select min(cutoff) as first, max(cutoff) as last from kpi.truck")
        row: Any = cur.fetchone()
        return row["first"], row["last"]
