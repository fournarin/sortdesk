# 2. PostgreSQL in Docker, KPIs as dbt models

Status: accepted (my call, Dec 2026)

PostgreSQL gives a read-only role for the agent and a per-role statement timeout, which
is most of the agent's database safety (db/init/02_roles.sql). dbt keeps every KPI as
SQL with tests and docs next to it, built into the `mart` schema. (What the agent reads is in `kpi`, see ADR-008.)

Rejected: DuckDB. Lighter, but no roles to keep the agent away from the answer key.
