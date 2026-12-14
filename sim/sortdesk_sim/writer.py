"""Write a SimResult into PostgreSQL with COPY."""

from __future__ import annotations

import io
import json
from datetime import timedelta

import numpy as np
import pandas as pd
import psycopg

from .engine import EV_NAMES, SimResult
from .reference import SHIFT_START_MIN

SYMPTOMS = {
    "sorter_down": "inducts drop to zero, floor backlog grows, the next trucks miss parcels",
    "sorter_slow": "sort throughput well under rated speed but not zero; backlog builds slowly",
    "late_inbound": "a few trucks arrive far after plan; their parcels miss the outbound cut-off",
    "absenteeism": "fewer staff present than planned for one role and shift; that stage slows",
    "chute_overflow": "missorts and rework jump for one destination for a few hours",
    "mislabel": "no-reads and rework jump, concentrated on one seller",
    "trip_cancelled": "one outbound truck never departs; its parcels roll to the next truck",
    "forecast_miss": "inbound volume far above forecast; every stage is short of staff",
}
INTERNAL = {"incident_id", "m0", "m1", "day_idx", "hub_idx", "target"}
SIZE = np.array(["S", "M", "L"])


def _nullable(a: np.ndarray) -> pd.Series:
    """Ids where <= 0 means 'none' -> nullable integer column."""
    return pd.Series(pd.array(a, dtype="Int64")).mask(a <= 0)


def _ts(t0, seconds: np.ndarray) -> pd.Series:
    """Seconds since t0 -> ISO text with +07 offset (NULL for -1)."""
    base = np.datetime64(t0.replace(tzinfo=None))
    s = pd.Series(np.datetime_as_string(base + seconds.astype("timedelta64[s]"), unit="s"))
    s = s.str.replace("T", " ") + "+07"
    s[seconds < 0] = None
    return s


def _copy(cur, table: str, df: pd.DataFrame, chunk: int = 2_000_000):
    cols = ",".join(df.columns)
    for i in range(0, len(df), chunk):
        buf = io.StringIO()
        df.iloc[i:i + chunk].to_csv(buf, index=False, header=False, na_rep="\\N")
        buf.seek(0)
        with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')") as cp:
            while data := buf.read(1 << 20):
                cp.write(data)


def _copy_events(cur, t0, ev: dict, chunk: int = 500_000):
    """Scan events are by far the largest table, so build and send them a slice at a time."""
    names = np.array([EV_NAMES[i] for i in range(len(EV_NAMES))])
    for i in range(0, len(ev["ts"]), chunk):
        part = {k: v[i:i + chunk] for k, v in ev.items()}
        _copy(cur, "ops.scan_event", pd.DataFrame(dict(
            parcel_id=part["parcel"] + 1, ts=_ts(t0, part["ts"]), event=names[part["event"]],
            station_id=_nullable(part["station"]), chute_id=_nullable(part["chute"]),
            staff_id=_nullable(part["staff"]), trip_id=_nullable(part["trip"]))))


def write(res: SimResult, dsn: str, schema_sql: list[str], log=print) -> None:
    sc, ref, tb = res.scenario, res.ref, res.tables
    t0 = sc.t0
    minute = lambda m: _ts(t0, np.asarray(m, dtype=np.int64) * 60)

    with psycopg.connect(dsn, autocommit=False) as conn, conn.cursor() as cur:
        cur.execute("drop schema if exists ref, ops, truth, mart, kpi cascade")
        for sql in schema_sql:
            cur.execute(sql)

        log("reference")
        _copy(cur, "ref.dest_hub", pd.DataFrame(ref.hubs)[["hub_id", "code", "name_th", "name_en", "region"]])
        _copy(cur, "ref.chute", pd.DataFrame(ref.chutes))
        _copy(cur, "ref.station", pd.DataFrame(ref.stations))
        _copy(cur, "ref.staff", pd.DataFrame(ref.staff)[["staff_id", "role", "home_shift", "skill_level"]])
        routes = pd.DataFrame(ref.routes)
        fmt = lambda m: [f"{(x % 1440) // 60:02d}:{x % 60:02d}" for x in m]
        _copy(cur, "ref.outbound_route", pd.DataFrame(dict(
            route_id=routes.route_id, hub_id=routes.hub_id, depart_time=fmt(routes.depart_min),
            cutoff_time=fmt(routes.cutoff_min), departs_next_day=routes.depart_min >= 1440,
            capacity=routes.capacity)))

        log("inbound trips and parcels")
        ti = tb["trips_in"]
        n_in = len(ti["count"])
        _copy(cur, "ops.inbound_trip", pd.DataFrame(dict(
            trip_id=np.arange(1, n_in + 1), origin_code=ti["origin"], planned_arrival=minute(ti["planned"]),
            actual_arrival=minute(np.maximum(ti["actual"], 0)), dock_station_id=1 + ti["dock"],
            unload_start=_ts(t0, np.where(ti["unload_start"] >= 0, ti["unload_start"] * 60, -1)),
            parcel_count=ti["count"])))
        p = tb["parcels"]
        n = len(p["trip"])
        _copy(cur, "ops.parcel", pd.DataFrame(dict(
            parcel_id=np.arange(1, n + 1), inbound_trip_id=p["trip"] + 1, dest_hub_id=p["hub"] + 1,
            seller_id=p["seller"], size_class=SIZE[p["size"]], planned_chute_id=p["chute"],
            promised_trip_id=_nullable(p["promised"]))))

        log("outbound trips")
        ot = pd.DataFrame(tb["out_trips"])
        _copy(cur, "ops.outbound_trip", pd.DataFrame(dict(
            trip_id=ot.trip_id, route_id=ot.route_id, dest_hub_id=ot.hub_idx + 1,
            cutoff=minute(ot.cutoff_min), planned_departure=minute(ot.planned_depart_min),
            actual_departure=_ts(t0, ot.actual_depart_min.fillna(-1).astype(np.int64).where(
                ot.actual_depart_min.fillna(-1) < sc.days * 1440, -1).to_numpy() * 60),
            capacity=ot.capacity, loaded_count=ot.get("loaded", 0).fillna(0).astype(int),
            status=np.where(ot.cancelled, "cancelled",
                            np.where(ot.actual_depart_min.fillna(10**9) < sc.days * 1440, "departed", "scheduled")))))
        # keep the table inside the period
        cur.execute("delete from ops.outbound_trip where planned_departure >= %s and loaded_count = 0",
                    (t0 + timedelta(days=sc.days + 1),))

        log(f"scan events ({len(tb['events']['ts']):,})")
        _copy_events(cur, t0, tb["events"])

        log("sorter, staffing, forecast")
        _copy(cur, "ops.sorter_state", pd.DataFrame(dict(
            start_ts=minute([r[0] for r in tb["sorter"]]), end_ts=minute([r[1] for r in tb["sorter"]]),
            state=[r[2] for r in tb["sorter"]], reason_code=[r[3] for r in tb["sorter"]])))
        cur.execute("delete from ops.sorter_state where start_ts >= %s", (t0 + timedelta(days=sc.days),))
        at = pd.DataFrame(tb["attendance"])
        at["shift_date"] = [(sc.start + timedelta(days=int(m // 1440))).isoformat() for m in at.shift_start_min]
        _copy(cur, "ops.attendance", at[["staff_id", "shift_date", "shift", "status", "minutes_worked"]])
        lp = pd.DataFrame(tb["labor_plan"])
        lp["shift_date"] = [(sc.start + timedelta(days=int(m // 1440))).isoformat() for m in lp.shift_start_min]
        _copy(cur, "ops.labor_plan", lp[["shift_date", "shift", "role", "planned_heads"]])
        fc = tb["forecast"]
        _copy(cur, "ops.volume_forecast", pd.DataFrame(dict(
            forecast_hour=minute(np.arange(len(fc)) * 60), parcels=np.round(fc).astype(int))))

        log("answer key")
        rows = []
        for inc in tb["incidents"]:
            if "m0" in inc:
                s0, s1 = inc["m0"], inc["m1"]
            else:
                s0 = inc["day_idx"] * 1440
                s1 = s0 + 1440
                if inc["type"] == "absenteeism":
                    s0 = inc["day_idx"] * 1440 + SHIFT_START_MIN[inc["shift"]]
                    s1 = s0 + 480
            target = inc.get("target") or inc.get("hub") or (f"{inc['role']} {inc['shift']}" if "role" in inc else None)
            params = {k: v for k, v in inc.items() if k not in INTERNAL}
            rows.append(dict(incident_id=inc["incident_id"], type=inc["type"], start_ts=s0, end_ts=s1,
                             target=target, params=json.dumps(params, ensure_ascii=False),
                             expected_symptoms=SYMPTOMS[inc["type"]]))
        idf = pd.DataFrame(rows)
        idf["start_ts"], idf["end_ts"] = minute(idf.start_ts), minute(idf.end_ts)
        _copy(cur, "truth.incident", idf)
        cz = tb["causes"]
        _copy(cur, "truth.parcel_cause", pd.DataFrame(dict(parcel_id=cz["parcel"] + 1, incident_id=cz["incident"])))

        log("indexes")
        for sql in (
            "create index on ops.scan_event (parcel_id)",
            "create index on ops.scan_event (event, ts)",
            "create index on ops.scan_event (ts)",
            "create index on ops.parcel (dest_hub_id)",
            "create index on ops.parcel (inbound_trip_id)",
            "create index on ops.outbound_trip (dest_hub_id, planned_departure)",
            "create index on truth.parcel_cause (incident_id)",
        ):
            cur.execute(sql)
        conn.commit()
        cur.execute("analyze")
        conn.commit()
