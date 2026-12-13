"""The simulated period, demand shape and the incidents we inject.

Every incident here is written to truth.incident. The agent never sees that
schema; the eval set uses it as the answer key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

TZ = timezone(timedelta(hours=7))  # Asia/Bangkok, no DST

# Share of a day's inbound parcels arriving in each hour (pickup runs in the
# afternoon, trucks reach the hub in the evening).
HOURLY_ARRIVAL = [3, 2, 1.5, 1, 0.5, 0.5, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6, 7, 8, 9, 10, 10, 9, 7, 5]

# Monday carries the weekend's orders.
WEEKDAY_FACTOR = {0: 1.15, 1: 1.05, 2: 1.0, 3: 0.98, 4: 0.97, 5: 0.9, 6: 0.8}

# Sale days hit the hub one to two days later, when sellers ship.
CAMPAIGN_FACTOR = {
    date(2026, 12, 12): 1.25,
    date(2026, 12, 13): 2.0,
    date(2026, 12, 14): 1.8,
    date(2026, 12, 15): 1.35,
    date(2026, 12, 16): 1.1,
    date(2026, 12, 26): 1.3,  # payday on the 25th
    date(2026, 12, 27): 1.2,
}


@dataclass
class Scenario:
    start: date = date(2026, 11, 30)
    days: int = 28
    base_daily: int = 100_000
    seed: int = 7
    incidents: list[dict] = field(default_factory=list)

    @property
    def t0(self) -> datetime:
        return datetime(self.start.year, self.start.month, self.start.day, tzinfo=TZ)

    def minute(self, stamp: str) -> int:
        """'2026-12-13 19:55' (Bangkok time) -> minutes since the start."""
        dt = datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        return int((dt - self.t0).total_seconds() // 60)

    def day_index(self, d: str) -> int:
        return (date.fromisoformat(d) - self.start).days


def default_incidents() -> list[dict]:
    """Hand-placed so the story day (13 Dec) overlaps three causes, and some
    days stay clean so the agent can be tested on 'nothing went wrong'.

    Clean days: 1, 4, 7, 11, 17, 19, 22, 25 Dec.
    """
    return [
        dict(type="sorter_down", start="2026-12-02 21:10", minutes=35, reason="belt_jam"),
        dict(type="late_inbound", day="2026-12-03", n_trips=3, delay=(70, 160)),
        dict(type="absenteeism", day="2026-12-05", shift="night", role="induct", extra_absent=0.35),
        dict(type="chute_overflow", start="2026-12-06 18:30", minutes=150, hub="CMI"),
        dict(type="sorter_slow", start="2026-12-08 18:00", minutes=240, speed=0.45, reason="scanner_degraded"),
        dict(type="mislabel", day="2026-12-09", noread_share=0.4),
        dict(type="trip_cancelled", day="2026-12-10", hub="SKA"),
        dict(type="forecast_miss", day="2026-12-13", factor=0.65),
        dict(type="forecast_miss", day="2026-12-14", factor=0.7),
        dict(type="sorter_down", start="2026-12-13 19:55", minutes=35, reason="motor_overheat"),
        dict(type="absenteeism", day="2026-12-13", shift="evening", role="induct", extra_absent=0.3),
        dict(type="late_inbound", day="2026-12-14", n_trips=4, delay=(60, 180)),
        dict(type="chute_overflow", start="2026-12-16 20:00", minutes=120, hub="KKN"),
        dict(type="sorter_down", start="2026-12-18 02:10", minutes=60, reason="power_dip"),
        dict(type="absenteeism", day="2026-12-20", shift="evening", role="unload", extra_absent=0.3),
        dict(type="trip_cancelled", day="2026-12-21", hub="CMI"),
        dict(type="sorter_slow", start="2026-12-23 19:00", minutes=180, speed=0.5, reason="scanner_degraded"),
        dict(type="mislabel", day="2026-12-24", noread_share=0.35),
        dict(type="late_inbound", day="2026-12-26", n_trips=3, delay=(60, 150)),
    ]
