"""Minute-step flow simulation of one sort center.

Parcels move through four queues, each served first-in first-out at a
capacity that changes minute by minute with staffing and sorter state:

    truck arrives -> unload (docks) -> induct + sorter -> chute -> load -> truck departs
                                    \\-> manual sort (large parcels, no-reads, mis-sorts)

The model is a deterministic function of the scenario and its seed.

TODO(Narinthon): PLACEHOLDER. This is a stand-in so the rest of the project has
data to work with. I want to write the simulator logic myself; rewrite it here and
keep tests/test_sim.py passing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

import numpy as np

from .reference import (
    N_DOCKS,
    N_INDUCT,
    POOL_PER_SHIFT,
    ROLES,
    SHIFT_START_MIN,
    SHIFTS,
    Reference,
    build_reference,
)
from .scenario import CAMPAIGN_FACTOR, HOURLY_ARRIVAL, WEEKDAY_FACTOR, Scenario

SORTER_PPH = 13_000
SORTER_EFFICIENCY = 0.85
UNLOAD_PPH_PER_DOCK = 1500
MANUAL_PPH = 500
SKILL_PPH = {1: 1500, 2: 1700, 3: 1900}
SLA_PROCESS_MIN = 150  # a parcel is promised the first truck whose cut-off is 2.5 h after arrival
MEAN_TRIP_PARCELS = 2000
EV = {"arrive": 0, "unload": 1, "induct": 2, "noread": 3, "sort": 4, "missort": 5, "rework": 6, "load": 7, "depart": 8}
EV_NAMES = {v: k for k, v in EV.items()}


@dataclass
class SimResult:
    scenario: Scenario
    ref: Reference
    tables: dict  # name -> dict of numpy columns or list of dicts


def _shift_instances(days: int):
    """(index, day, shift, start_min) for every shift touching the horizon."""
    out = []
    for d in range(-1, days + 1):
        for s in SHIFTS:
            start = d * 1440 + SHIFT_START_MIN[s]
            if start + 480 <= 0:
                continue
            out.append((len(out), d, s, start))
    return out


def simulate(sc: Scenario | None = None) -> SimResult:
    sc = sc or Scenario()
    rng = np.random.default_rng(sc.seed)
    ref = build_reference(rng)
    D = sc.days
    H_END = D * 1440  # minutes; nothing after this is written
    T = H_END + 1440  # one extra day to flush queues
    incidents = _resolve_incidents(sc, ref, rng)

    # ---------------------------------------------------------------- demand
    hourly = np.array(HOURLY_ARRIVAL, float)
    hourly /= hourly.sum()
    day_volume, day_expected = [], []
    for d in range(D):
        day = sc.start + timedelta(days=d)
        expected = sc.base_daily * WEEKDAY_FACTOR[day.weekday()] * CAMPAIGN_FACTOR.get(day, 1.0)
        day_expected.append(expected)
        day_volume.append(int(expected * rng.lognormal(0, 0.04)))

    trip_rows = []
    for d, vol in enumerate(day_volume):
        n = max(1, round(vol / MEAN_TRIP_PARCELS))
        hours = rng.choice(24, size=n, p=hourly)
        mins = np.sort(d * 1440 + hours * 60 + rng.integers(0, 60, size=n))
        counts = rng.multinomial(vol, rng.dirichlet(np.full(n, 8.0)))
        for m, c in zip(mins, counts):
            if c == 0:
                continue
            delay = int(np.clip(rng.normal(0, 8), -20, 30))
            trip_rows.append([int(m), int(m) + delay, int(c), f"FM-{int(rng.integers(1, 13)):02d}"])
    trips_in = np.array([r[:3] for r in trip_rows], dtype=np.int64)
    trip_origin = [r[3] for r in trip_rows]
    n_in = len(trips_in)
    late_trip_incident = np.full(n_in, -1)
    for inc in incidents:
        if inc["type"] != "late_inbound":
            continue
        d = inc["day_idx"]
        cand = np.where((trips_in[:, 0] >= d * 1440 + 17 * 60) & (trips_in[:, 0] < d * 1440 + 22 * 60))[0]
        chosen = rng.choice(cand, size=min(inc["n_trips"], len(cand)), replace=False)
        lo, hi = inc["delay"]
        for k in chosen:
            trips_in[k, 1] = trips_in[k, 0] + int(rng.integers(lo, hi + 1))
            late_trip_incident[k] = inc["incident_id"]
        inc["target"] = ",".join(f"IN-{k + 1}" for k in sorted(chosen))
    trips_in[:, 1] = np.maximum(trips_in[:, 1], 0)

    # ---------------------------------------------------------------- parcels
    N = int(trips_in[:, 2].sum())
    p_trip = np.repeat(np.arange(n_in), trips_in[:, 2])
    p_arrive_min = trips_in[p_trip, 1]
    p_hub = rng.choice(len(ref.hubs), size=N, p=ref.hub_weight)
    p_size = rng.choice(3, size=N, p=[0.7, 0.25, 0.05])  # S, M, L
    p_seller = (rng.zipf(1.4, size=N) % 5000) + 1
    chute_pick = rng.random(N)
    p_chute = np.empty(N, np.int64)
    for h, ch in ref.hub_chutes.items():
        idx = np.where(p_hub == h)[0]
        p_chute[idx] = np.array(ch)[(chute_pick[idx] * len(ch)).astype(int)]

    # ---------------------------------------------------------------- forecast (made the day before)
    fc = np.zeros(D * 24)
    fc_miss = {inc["day_idx"]: inc["factor"] for inc in incidents if inc["type"] == "forecast_miss"}
    for d in range(D):
        base = day_expected[d]
        if d in fc_miss:
            base *= fc_miss[d]
        fc[d * 24:(d + 1) * 24] = base * hourly * rng.lognormal(0, 0.05, size=24)

    # ---------------------------------------------------------------- staffing
    insts = _shift_instances(D)
    absent_extra = {}
    for inc in incidents:
        if inc["type"] == "absenteeism":
            absent_extra[(inc["day_idx"], inc["shift"], inc["role"])] = inc["extra_absent"]
    staff_by_pool = {}
    for s in ref.staff:
        staff_by_pool.setdefault((s["home_shift"], s["role"]), []).append(s)

    unloaders = np.zeros(T, int)
    induct_pph = np.zeros(T)
    manual_n = np.zeros(T, int)
    attendance, labor_plan = [], []
    present_ids = {}  # (inst, role) -> np.array of staff ids
    yard_bl = sort_bl = 0.0
    for inst, d, s, start in insts:
        hrs = [(start // 60 + k) for k in range(8)]
        f = np.array([fc[min(max(h, 0), D * 24 - 1)] for h in hrs])
        peak, total = f.max(), f.sum()
        # The planner works hour by hour from the forecast and carries the
        # backlog it expects into the next shift, so a forecast miss leaves
        # every following shift short.
        n_unl, yard_bl = _plan_heads(yard_bl, f, UNLOAD_PPH_PER_DOCK / 2, 4, min(POOL_PER_SHIFT["unload"], 2 * N_DOCKS))
        n_ind, sort_bl = _plan_heads(sort_bl, f, 1700 * 0.95, 2, POOL_PER_SHIFT["induct"],
                                     max_rate=SORTER_PPH * SORTER_EFFICIENCY, stations=N_INDUCT)
        plan = {
            "unload": n_unl,
            "induct": n_ind,
            "manual_sort": int(np.clip(math.ceil(peak * 0.06 / MANUAL_PPH) + 1, 2, POOL_PER_SHIFT["manual_sort"])),
            "load": int(np.clip(math.ceil(total / (8 * 1500)) + 4, 4, POOL_PER_SHIFT["load"])),
        }
        lo, hi = max(start, 0), min(start + 480, T)
        for role in ROLES:
            pool = staff_by_pool[(s, role)]
            chosen = rng.choice(len(pool), size=plan[role], replace=False)
            p_abs = 0.05 + absent_extra.get((d, s, role), 0.0)
            here = []
            for k in chosen:
                st = pool[k]
                r = rng.random()
                if r < p_abs:
                    status, late = "absent", 0
                elif r < p_abs + 0.04:
                    status, late = "late", int(rng.integers(10, 41))
                else:
                    status, late = "present", 0
                if start >= 0 and d < D:
                    attendance.append(dict(staff_id=st["staff_id"], shift_start_min=start, shift=s, status=status,
                                           minutes_worked=0 if status == "absent" else 480 - late))
                if status != "absent":
                    here.append(st)
            present_ids[(inst, role)] = np.array([h["staff_id"] for h in here], dtype=np.int64)
            if start >= 0 and d < D:
                labor_plan.append(dict(shift_start_min=start, shift=s, role=role, planned_heads=plan[role]))
            if hi <= lo:
                continue
            if role == "unload":
                unloaders[lo:hi] += len(here)
            elif role == "induct":
                rates = sorted((SKILL_PPH[h["skill_level"]] for h in here), reverse=True)[:N_INDUCT]
                induct_pph[lo:hi] += sum(rates)
            elif role == "manual_sort":
                manual_n[lo:hi] += len(here)

    # ---------------------------------------------------------------- sorter state
    state = np.ones(T)  # speed multiplier
    sorter_rows = []
    for d in range(D + 1):  # micro stops: part of normal life, not incidents
        for _ in range(int(rng.integers(1, 4))):
            m0 = d * 1440 + int(rng.integers(0, 1440))
            dur = int(rng.integers(2, 7))
            state[m0:m0 + dur] = 0
            sorter_rows.append((m0, m0 + dur, "down", "micro_stop"))
    for inc in incidents:
        if inc["type"] in ("sorter_down", "sorter_slow"):
            speed = 0.0 if inc["type"] == "sorter_down" else inc["speed"]
            state[inc["m0"]:inc["m1"]] = speed
            sorter_rows.append((inc["m0"], inc["m1"], "down" if speed == 0 else "slow", inc["reason"]))
    sorter_rows.sort()

    # ---------------------------------------------------------------- unload (docks)
    order = np.argsort(trips_in[:, 1], kind="stable")
    dock_free = np.zeros(N_DOCKS, int)
    trip_dock = np.zeros(n_in, int)
    trip_unload_start = np.full(n_in, -1)
    qi = 0
    waiting = []
    shift_at = {start: (inst, d, sh) for inst, d, sh, start in insts if start >= 0}
    ot = {}  # (inst, role) -> extra heads called in by the shift lead
    for t in range(T):
        while qi < n_in and trips_in[order[qi], 1] <= t:
            waiting.append(order[qi])
            qi += 1
        if t in shift_at and waiting:
            # trucks queuing in the yard at shift change: call in two more unloaders per backlog of 4k
            yard = int(trips_in[waiting, 2].sum())
            if yard > 4000:
                inst = shift_at[t][0]
                add = min(2 * math.ceil(yard / 4000), 2 * N_DOCKS - unloaders[t])
                if add > 0:
                    unloaders[t:t + 480] += add
                    ot[(inst, "unload")] = add
        if not waiting:
            if qi >= n_in:
                break
            continue
        open_docks = min(N_DOCKS, unloaders[t] // 2)
        for dk in range(open_docks):
            if not waiting:
                break
            if dock_free[dk] <= t:
                k = waiting.pop(0)
                trip_dock[k] = dk
                trip_unload_start[k] = t
                dock_free[dk] = t + math.ceil(trips_in[k, 2] * 60 / UNLOAD_PPH_PER_DOCK)
    # per-parcel unload second: sequential within the truck
    first = np.concatenate([[0], np.cumsum(trips_in[:, 2])[:-1]])
    pos = np.arange(N) - first[p_trip]
    unload_s = trip_unload_start[p_trip] * 60 + ((pos + 1) * 3600 / UNLOAD_PPH_PER_DOCK).astype(np.int64)
    unload_s[trip_unload_start[p_trip] < 0] = -1
    arrive_s = p_arrive_min * 60
    planned_arr_s = trips_in[p_trip, 0] * 60  # the promise is made against the planned arrival

    # ---------------------------------------------------------------- induct + sorter
    noread = rng.random(N) < 0.003
    noread_inc = np.full(N, -1)
    for inc in incidents:
        if inc["type"] == "mislabel":
            d = inc["day_idx"]
            on_day = np.where((p_arrive_min // 1440) == d)[0]
            sellers, cnt = np.unique(p_seller[on_day], return_counts=True)
            rank = np.argsort(-cnt)
            pick = 5 + (inc["incident_id"] * 3) % 10  # a mid-sized seller, not the biggest
            seller = int(sellers[rank[min(pick, len(rank) - 1)]])
            inc["target"] = f"seller {seller}"
            hit = on_day[(p_seller[on_day] == seller) & (rng.random(len(on_day)) < inc["noread_share"])]
            noread[hit] = True
            noread_inc[hit] = inc["incident_id"]
    machine = p_size < 2
    m_idx = np.where(machine & (unload_s >= 0))[0]
    m_idx = m_idx[np.argsort(unload_s[m_idx], kind="stable")]
    cap_pm = np.minimum(induct_pph, SORTER_PPH * SORTER_EFFICIENCY * state) / 60.0
    induct_s = np.full(N, -1, np.int64)
    u_min = unload_s[m_idx] // 60
    ptr, acc = 0, 0.0
    arr_sorted = np.sort(p_arrive_min[m_idx])
    absent_shift = {(inc["day_idx"], inc["shift"]) for inc in incidents
                    if inc["type"] == "absenteeism" and inc["role"] == "induct"}
    for t in range(T):
        if ptr >= len(m_idx):
            break
        if t in shift_at:
            # shift lead sees the backlog and calls in up to three inductors
            # (only one on a night when people are already calling in sick)
            backlog = int(np.searchsorted(arr_sorted, t, side="right")) - ptr  # yard + floor
            if backlog > 5000:
                inst, d, sh = shift_at[t]
                here = len(present_ids.get((inst, "induct"), []))
                room = 1 if (d, sh) in absent_shift else 3
                add = max(0, min(N_INDUCT, here + room) - here)
                if add:
                    induct_pph[t:t + 480] += add * 1700
                    cap_pm[t:t + 480] = np.minimum(induct_pph[t:t + 480],
                                                   SORTER_PPH * SORTER_EFFICIENCY * state[t:t + 480]) / 60.0
                    ot[(inst, "induct")] = add
        acc += cap_pm[t]
        ready = int(np.searchsorted(u_min, t, side="right"))
        take = min(int(acc), ready - ptr)
        if take <= 0:
            if ready == ptr:
                acc = min(acc, cap_pm[t])  # idle capacity is not banked
            continue
        acc = min(acc - take, cap_pm[t] + 1)
        sel = m_idx[ptr:ptr + take]
        induct_s[sel] = np.maximum(t * 60 + rng.integers(0, 60, size=take), unload_s[sel] + 20)
        ptr += take

    # staff called in by shift leads work overtime from another shift's pool
    inst_info = {inst: (d, sh, start) for inst, d, sh, start in insts}
    for (inst, role), k in sorted(ot.items()):
        d, sh, start = inst_info[inst]
        here = set(present_ids.get((inst, role), []).tolist())
        others = [x["staff_id"] for x in ref.staff if x["role"] == role and x["home_shift"] != sh
                  and x["staff_id"] not in here]
        extra = rng.choice(others, size=min(k, len(others)), replace=False)
        present_ids[(inst, role)] = np.concatenate([present_ids.get((inst, role), np.array([], np.int64)), extra])
        if 0 <= start and d < D:
            for sid in extra:
                attendance.append(dict(staff_id=int(sid), shift_start_min=start, shift=sh, status="overtime",
                                       minutes_worked=480))

    sort1_s = np.full(N, -1, np.int64)  # first sort (may be the wrong chute)
    missort = np.zeros(N, bool)
    missort_inc = np.full(N, -1)
    inducted = induct_s >= 0
    ok = inducted & ~noread
    sort1_s[ok] = induct_s[ok] + rng.integers(40, 150, size=ok.sum())
    p_miss = np.where(ok, 0.002, 0.0)
    for inc in incidents:
        if inc["type"] == "chute_overflow":
            hub = inc["hub_idx"]
            win = ok & (p_hub == hub) & (sort1_s >= inc["m0"] * 60) & (sort1_s < inc["m1"] * 60)
            p_miss = np.where(win, 0.15, p_miss)  # full chute: parcels recirculate and land wrong
            inc["_win"] = win
    missort = ok & (rng.random(N) < p_miss)
    for inc in incidents:
        if inc["type"] == "chute_overflow":
            missort_inc[missort & inc.pop("_win")] = inc["incident_id"]
    wrong_chute = np.where(missort, rng.integers(1, len(ref.chutes) + 1, size=N), p_chute)

    # ---------------------------------------------------------------- manual queue
    rework_in = np.full(N, -1, np.int64)
    nr = inducted & noread
    rework_in[nr] = induct_s[nr] + rng.integers(60, 300, size=nr.sum())
    detect_s = np.full(N, -1, np.int64)
    detect_s[missort] = sort1_s[missort] + rng.integers(600, 2700, size=missort.sum())
    rework_in[missort] = detect_s[missort]
    man_arr = np.where(p_size == 2, unload_s, rework_in)  # -1 = not (yet) in the manual queue
    man_idx = np.where(man_arr >= 0)[0]
    man_idx = man_idx[np.argsort(man_arr[man_idx], kind="stable")]
    man_s = np.full(N, -1, np.int64)
    a_min = man_arr[man_idx] // 60
    mcap = manual_n * MANUAL_PPH / 60.0
    ptr, acc = 0, 0.0
    for t in range(T):
        if ptr >= len(man_idx):
            break
        acc += mcap[t]
        ready = int(np.searchsorted(a_min, t, side="right"))
        take = min(int(acc), ready - ptr)
        if take <= 0:
            if ready == ptr:
                acc = min(acc, mcap[t])
            continue
        acc = min(acc - take, mcap[t] + 1)
        sel = man_idx[ptr:ptr + take]
        man_s[sel] = np.maximum(t * 60 + rng.integers(0, 60, size=take), man_arr[sel] + 30)
        ptr += take
    final_sort_s = np.full(N, -1, np.int64)
    good = machine & ~noread & ~missort & (sort1_s >= 0)
    final_sort_s[good] = sort1_s[good]
    large = (p_size == 2) & (man_s >= 0)
    final_sort_s[large] = man_s[large]
    rw = (noread | missort) & (man_s >= 0)
    final_sort_s[rw] = man_s[rw] + rng.integers(30, 120, size=rw.sum())

    # ---------------------------------------------------------------- outbound trips
    out_trips = []  # dict rows
    cancel = {
        (inc["day_idx"], inc["hub_idx"]): inc["incident_id"] for inc in incidents if inc["type"] == "trip_cancelled"
    }
    hub_trips = {h: [] for h in range(len(ref.hubs))}
    for r in ref.routes:
        h = r["hub_id"] - 1
        main = r["route_id"] == ref.hub_route[h][0]
        for d in range(-1, D + 1):
            dep = d * 1440 + r["depart_min"]
            if dep < 60 or dep > T:
                continue
            cancelled = main and (d, h) in cancel
            row = dict(trip_id=len(out_trips) + 1, route_id=r["route_id"], hub_idx=h, planned_depart_min=dep,
                       cutoff_min=r["cutoff_min"] + d * 1440, capacity=0 if cancelled else r["capacity"],
                       route_capacity=r["capacity"], cancelled=cancelled,
                       incident_id=cancel.get((d, h), -1) if cancelled else -1)
            out_trips.append(row)
            hub_trips[h].append(row)
    p_out = np.full(N, -1)
    p_promised = np.full(N, -1)
    for h, trips in hub_trips.items():
        trips.sort(key=lambda r: r["cutoff_min"])
        cut = np.array([r["cutoff_min"] for r in trips]) * 60
        idx = np.where(p_hub == h)[0]
        p_promised[idx] = [trips[k]["trip_id"] if k < len(trips) else -1
                           for k in np.searchsorted(cut, planned_arr_s[idx] + SLA_PROCESS_MIN * 60, side="left")]
        done = idx[final_sort_s[idx] >= 0]
        done = done[np.argsort(final_sort_s[done], kind="stable")]
        cand = np.searchsorted(cut, final_sort_s[done], side="left")
        ptr = 0
        for k, tr in enumerate(trips):
            hi = int(np.searchsorted(cand, k, side="right"))
            take = min(tr["capacity"], hi - ptr)
            if take > 0:
                p_out[done[ptr:ptr + take]] = tr["trip_id"]
                ptr += take
            tr["loaded"] = max(take, 0)
    for tr in out_trips:
        load = tr.get("loaded", 0)
        delay = max(-5, int(rng.normal(3, 5)))
        if tr["route_capacity"] and load > 0.9 * tr["route_capacity"]:
            delay += int(rng.integers(10, 31))
        tr["actual_depart_min"] = None if tr["cancelled"] else tr["planned_depart_min"] + delay

    dep_actual = np.array(
        [-1] + [tr["actual_depart_min"] if tr["actual_depart_min"] is not None else -1 for tr in out_trips]
    )
    dep_planned = np.array([-1] + [tr["planned_depart_min"] for tr in out_trips])
    has_out = p_out > 0
    depart_s = np.where(has_out, dep_actual[np.maximum(p_out, 0)] * 60 + rng.integers(0, 60, size=N), -1)
    load_s = np.full(N, -1, np.int64)
    ls = np.maximum(final_sort_s + rng.integers(180, 900, size=N), depart_s - rng.integers(5400, 9000, size=N))
    ls = np.minimum(ls, depart_s - 180)
    ls = np.maximum(ls, final_sort_s + 60)
    load_s[has_out] = ls[has_out]

    # missed = left later than the truck it was promised
    prom_dep = np.where(p_promised > 0, dep_planned[np.maximum(p_promised, 0)], -1)
    out_dep = np.where(has_out, dep_planned[np.maximum(p_out, 0)], 10**9)
    missed = (p_promised > 0) & (prom_dep < H_END) & (out_dep > prom_dep)

    # ---------------------------------------------------------------- ground truth causes
    causes_p, causes_i = [], []

    def add(mask, iid):
        ids = np.where(mask & missed)[0]
        causes_p.append(ids)
        causes_i.append(np.full(len(ids), iid))

    late_set = late_trip_incident[p_trip]
    for inc in incidents:
        iid, typ = inc["incident_id"], inc["type"]
        if typ == "late_inbound":
            add(late_set == iid, iid)
        elif typ == "mislabel":
            add(noread_inc == iid, iid)
        elif typ == "chute_overflow":
            add(missort_inc == iid, iid)
        elif typ == "trip_cancelled":
            tids = [tr["trip_id"] for tr in out_trips if tr["incident_id"] == iid]
            add(np.isin(p_promised, tids), iid)
        elif typ in ("sorter_down", "sorter_slow"):
            s0, s1 = inc["m0"] * 60, inc["m1"] * 60
            add(machine & (unload_s < s1) & ((induct_s > s0) | (induct_s < 0)), iid)
        elif typ == "absenteeism":
            s0 = (inc["day_idx"] * 1440 + SHIFT_START_MIN[inc["shift"]]) * 60
            s1 = s0 + 480 * 60
            if inc["role"] == "unload":
                add((arrive_s < s1) & (unload_s > s0), iid)
            else:
                add(machine & (unload_s < s1) & ((induct_s > s0) | (induct_s < 0)), iid)
        elif typ == "forecast_miss":
            add((p_arrive_min // 1440) == inc["day_idx"], iid)
    cause_parcel = np.concatenate(causes_p) if causes_p else np.array([], int)
    cause_inc = np.concatenate(causes_i) if causes_i else np.array([], int)

    # ---------------------------------------------------------------- events
    inst_of = _inst_lookup(insts)
    ev_cols = _build_events(
        N, H_END * 60, rng, ref, present_ids, inst_of,
        dict(arrive=arrive_s, unload=unload_s, induct=induct_s, sort1=sort1_s, noread=noread, missort=missort,
             detect=detect_s, man=man_s, final=final_sort_s, load=load_s, depart=depart_s, size=p_size,
             chute=p_chute, wrong_chute=wrong_chute, trip_dock=trip_dock[p_trip], out=p_out, in_trip=p_trip),
    )

    tables = dict(
        trips_in=dict(planned=trips_in[:, 0], actual=trips_in[:, 1], count=trips_in[:, 2], origin=trip_origin,
                      dock=trip_dock, unload_start=trip_unload_start),
        parcels=dict(trip=p_trip, hub=p_hub, size=p_size, seller=p_seller, chute=p_chute, promised=p_promised),
        events=ev_cols,
        out_trips=out_trips,
        sorter=sorter_rows,
        attendance=attendance,
        labor_plan=labor_plan,
        forecast=fc,
        incidents=incidents,
        causes=dict(parcel=cause_parcel, incident=cause_inc),
        _debug=dict(missed=missed, has_out=has_out, final=final_sort_s, arrive=arrive_s, induct=induct_s,
                    unload=unload_s, depart=depart_s, promised=p_promised, out=p_out, hub=p_hub, h_end=H_END),
    )
    return SimResult(sc, ref, tables)


def _plan_heads(backlog, fc_hours, rate_per_head, lo, hi, max_rate=None, stations=None):
    """Fewest heads that leave at most 2,000 parcels waiting at shift end."""
    for k in range(lo, hi + 1):
        rate = min(k, stations or k) * rate_per_head
        if max_rate:
            rate = min(rate, max_rate)
        b = backlog
        for f in fc_hours:
            b = max(0.0, b + f - rate)
        if b <= 2000 or k == hi:
            return k, b
    return hi, b


def _resolve_incidents(sc: Scenario, ref: Reference, rng) -> list[dict]:
    code_to_idx = {h["code"]: i for i, h in enumerate(ref.hubs)}
    out = []
    from .scenario import default_incidents

    for i, raw in enumerate(sc.incidents or default_incidents()):
        inc = dict(raw)
        inc["incident_id"] = i + 1
        if "start" in inc:
            inc["m0"] = sc.minute(inc["start"])
            inc["m1"] = inc["m0"] + inc["minutes"]
            inc["day_idx"] = inc["m0"] // 1440
        else:
            inc["day_idx"] = sc.day_index(inc["day"])
        if "hub" in inc:
            inc["hub_idx"] = code_to_idx[inc["hub"]]
        if 0 <= inc["day_idx"] < sc.days:
            out.append(inc)
    for i, inc in enumerate(out):  # ids stay dense when a short run drops some
        inc["incident_id"] = i + 1
    return out


def _inst_lookup(insts):
    """Map an absolute minute to the shift instance index working at that time."""
    starts = np.array([s for _, _, _, s in insts])
    order = np.argsort(starts)
    return starts[order], np.array([i for i, *_ in insts])[order]


def _staff_for(ts_s, role, rng, present_ids, inst_of):
    starts, ids = inst_of
    pos = np.searchsorted(starts, ts_s // 60, side="right") - 1
    inst = ids[np.clip(pos, 0, len(ids) - 1)]
    out = np.full(len(ts_s), -1, np.int64)
    for i in np.unique(inst):
        pool = present_ids.get((int(i), role))
        if pool is None or len(pool) == 0:
            continue
        m = inst == i
        out[m] = pool[rng.integers(0, len(pool), size=m.sum())]
    return out


def _build_events(N, end_s, rng, ref, present_ids, inst_of, c):
    dock_station = 1  # station ids: docks 1-8, induct 9-14, manual 15-20
    parts = []

    def emit(mask, ts, ev, station=None, chute=None, role=None, trip=None):
        idx = np.where(mask & (ts >= 0) & (ts < end_s))[0]
        if len(idx) == 0:
            return
        st = station[idx] if station is not None else np.full(len(idx), -1)
        ch = chute[idx] if chute is not None else np.full(len(idx), -1)
        tr = trip[idx] if trip is not None else np.full(len(idx), -1)
        sf = _staff_for(ts[idx], role, rng, present_ids, inst_of) if role else np.full(len(idx), -1)
        parts.append((idx, ts[idx], np.full(len(idx), EV[ev], np.int8), st, ch, sf, tr))

    allm = np.ones(N, bool)
    machine = c["size"] < 2
    induct_station = 9 + rng.integers(0, 6, size=N)
    manual_station = 15 + rng.integers(0, 6, size=N)
    emit(allm, c["arrive"], "arrive", station=dock_station + c["trip_dock"])
    emit(allm, c["unload"], "unload", station=dock_station + c["trip_dock"], role="unload")
    emit(machine, c["induct"], "induct", station=induct_station, role="induct")
    emit(c["noread"], np.where(c["induct"] >= 0, c["induct"] + 2, -1), "noread", station=induct_station)
    emit(machine & ~c["noread"], c["sort1"], "sort", chute=c["wrong_chute"])
    emit(c["missort"], c["detect"], "missort", chute=c["wrong_chute"])
    rework = (c["noread"] | c["missort"]) & (c["man"] >= 0)
    emit(rework, c["man"], "rework", station=manual_station, role="manual_sort")
    emit(rework, c["final"], "sort", station=manual_station, chute=c["chute"], role="manual_sort")
    emit(~machine, c["man"], "sort", station=manual_station, chute=c["chute"], role="manual_sort")
    emit(c["out"] > 0, c["load"], "load", chute=c["chute"], role="load", trip=c["out"])
    emit(c["out"] > 0, c["depart"], "depart", trip=c["out"])

    cols = [np.concatenate([p[i] for p in parts]) for i in range(7)]
    order = np.lexsort((cols[1], cols[0]))
    return dict(parcel=cols[0][order], ts=cols[1][order], event=cols[2][order], station=cols[3][order],
                chute=cols[4][order], staff=cols[5][order], trip=cols[6][order])
