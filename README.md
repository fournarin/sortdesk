# sortdesk

A desk for the shift lead of a parcel sort center: live KPIs, an agent you can ask
"why is the 21:45 Chiang Mai truck going to miss?", and a planner that says where to
move people. Everything runs on simulated data, because no real sort-center data is
public.

**Status:** work in progress. The simulator, database and KPI models are done, and a
thin path runs end to end: an API that answers "which truck is still waiting on the
most parcels" from SQL, and one page. The LLM agent, evals and the proper screens come
next. What it should do is in [SPEC.md](SPEC.md), why it is built this way in
[docs/adr](docs/adr), and how to work on it in [docs/development.md](docs/development.md).

## The sort center

A fictional mid-size hub with one cross-belt sorter, eight unloading docks, six
induct stations and 60 destination hubs (real Thai provinces, made-up volumes).
It runs from 30 Nov to 27 Dec 2026, around 100,000 parcels on a normal day and
about twice that when the 12.12 sale reaches the hub on 13 and 14 Dec.

The sorter is rated 13,000 parcels/hour, which is enough on a normal day and not
enough during 12.12. Backlog in that week comes from the capacity limit, not from
a script. Where a number comes from a source it is cited in
[docs/assumptions.md](docs/assumptions.md); the rest are labelled as assumptions.

## Incidents with an answer key

The simulator injects 19 incidents: sorter stops and slowdowns, late inbound
trucks, staff no-shows, a full chute, a seller with unreadable labels, a cancelled
truck and a forecast that missed 12.12. They change how the simulated floor
behaves, and the effects show up in the data the way they would in real life.

Each incident is recorded in `truth.incident`, and every parcel that missed its
truck because of one is linked in `truth.parcel_cause`. The agent's database
role cannot read the `truth` schema. The evals use it as the answer key.

Some days have no incident at all. Mondays still miss more parcels than other
days, because the weekend's orders arrive at once. That is part of the data on
purpose: not every bad day has a single cause.

## Run it

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
make data        # start PostgreSQL and load 28 days (about 2-3 minutes)
make data-small  # or 7 days
make kpi         # build the dbt models and run their tests
make app         # http://localhost:8000
make check       # lint, types, tests
```

Connect with `psql postgresql://postgres:postgres@localhost:5432/sortdesk`.

## Tables

| schema | what |
| --- | --- |
| `ref` | hubs, chutes, stations, staff, outbound routes |
| `ops` | inbound trucks, parcels, every scan, outbound trucks, sorter state, attendance, labour plan, volume forecast |
| `truth` | injected incidents and the parcels they made late (hidden from the agent) |
| `staging` | dbt views that clean up `ref` and `ops` (not visible to the agent) |
| `mart` | dbt tables the agent and the screens read |

A parcel's life is in `ops.scan_event`: `arrive`, `unload`, `induct`, `sort`,
`load`, `depart`, plus `noread`, `missort` and `rework` when something goes wrong.
A parcel is late when it leaves on a later truck than `ops.parcel.promised_trip_id`,
the first truck whose cut-off is at least 2.5 hours after the inbound truck was
planned to arrive.

## KPI models

Built with dbt in [`dbt/`](dbt). Each table has one row per thing in the second column.

| model | one row per | used for |
| --- | --- | --- |
| `fct_parcel_journey` | parcel | time in each stage, `sla_status` (on_time, missed, not_due) |
| `fct_outbound_trip` | outbound truck | parcels promised to it and how many made it |
| `fct_hourly_flow` | hour | parcels in and through each stage, backlog, sorter down minutes |
| `fct_shift_staffing` | shift and role | heads planned vs heads who showed up, overtime |
| `fct_daily_kpi` | day | on-time rate, dwell p50/p90, missort and no-read rates, forecast error |
| `parcel_progress` | parcel | the app's first tool (trucks at risk as of a time) |

`dbt build` runs the tests with the models, including checks that no parcel reaches a
stage before the previous one and that daily totals add up. `sla_status` uses each
truck's final status, so it says what happened, not what was known at a given time.
