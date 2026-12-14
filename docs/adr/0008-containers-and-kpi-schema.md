# 8. Run in containers; the agent reads one `kpi` schema

Status: accepted (Dec 2026)

Python and all libraries run in one dev image, so nothing is installed on the laptop.
CI installs with uv directly, because its machine is thrown away.

The agent's role can `select` from `kpi` and nothing else, with a 5 s statement
timeout. dbt decides what goes in there, which keeps final truck statuses and the raw
scans away from "as of" questions. Approved messages are written by a second role that
can only use `app.outbox`.

Rejected: letting the agent read `ref`, `ops` and `mart` directly. Simpler, but every
new query would then have to remember not to look into the future.

Limit: a role can raise its own `statement_timeout`, so the limit holds only because
the agent runs fixed queries. Revisit before any model-written SQL.
