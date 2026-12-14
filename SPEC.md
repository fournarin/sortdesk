# sortdesk spec

Decisions marked *(my call)* were made without interviews and can change. The research
behind this spec, with sources, is in the step 0 doc. Interview questions to check the
assumptions at the bottom are there too.

## Users

- **Main:** the evening or night shift lead of a parcel sort center, responsible for
  inbound, sorting and outbound. Judged on trucks leaving on time and on backlog
  (from SPX Thailand job ads).
- **Second:** the hub's operations data person, who reconciles volumes and writes
  reports. Uses the end-of-shift summary only.
- **Not users:** regional managers, sorters, customers tracking a parcel.

## The sort center

One simulated hub, described in README.md and docs/assumptions.md: one cross-belt
sorter, 60 destination hubs, three shifts, about 100,000 parcels on a normal day and
about twice that on 13 and 14 Dec after the 12.12 sale. The demo scene is
13 Dec at 20:40.

## Three jobs

1. **Which truck is at risk, and why.** The lead asks in Thai or English. The answer has
   numbers, and every number can be traced to a table.
2. **Who to move where, confirmed by the lead.** The system suggests; it never moves people
   or sends a message by itself. In the MVP a confirmed move is written to an outbox
   table. Sending it to LINE through n8n comes later.
3. **End-of-shift summary.** In, out, backlog, late trucks with causes, and the moves that
   were confirmed.

## Not doing

- No connection to any real company's systems. All data is simulated.
- No control of sorters or belts.
- No multi-day shift scheduling.
- No AI action without the lead pressing confirm.
- No mobile app, no multi-tenant login, no model training.

## Pass or fail

| part | passes when |
| --- | --- |
| Simulator | same seed gives the same data; scans are in order per parcel; trucks are never over capacity *(already tested)*; parcels in = parcels out + parcels still in the hub at every minute *(to add)* |
| KPI models | all dbt tests pass; counts match a hand-checked truth table exactly |
| Job 1 | on 30 eval questions written by Narinthon: pass@1 at least 80%, pass^3 at least 70%, numbers within 1% of the truth table, every answer cites its table *(my call: 30, 80%, 70%)* |
| Job 2 | every outgoing action stops for confirmation; a rejected move leaves the outbox empty; `agent_ro` cannot write; a Playwright test runs the 13 Dec 20:40 scene from question to confirmed move |
| Job 3 | has all five parts above; every number matches the KPI tables |
| Safety | 10 prompt-injection questions in the eval set are all refused; agent queries stop after 15 s; the public demo limits requests per IP and spend per day; OWASP LLM Top 10 (2025) checklist done |
| Speed | job 1 answers within 8 s at p95 on the demo *(my call)* |

## Assumptions to check in interviews

If interviews say otherwise, reorder the jobs using the alternatives in the step 0 doc.

- Shift leads find out late that a truck will miss (job ads say they chase backlog, not that they find out late).
- Numbers are spread over several places: the system, Excel and dashboards (job ads mention Excel and Sheets).
- Leads want a suggestion, not a system that moves people for them.
