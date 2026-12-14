# Development notes

What to build and why: SPEC.md. Tech choices: docs/adr/.

## Commands

- `make demo`: everything from nothing, page on http://localhost:8000
- `make data-demo` (to 13 Dec), `make data` (28 days): load data, then `make kpi`
- `make check`: ruff, mypy and pytest in the dev container. Run it before every commit.
- One test: `docker compose run --rm dev pytest tests/test_app.py -q -k <name>`
- Add a package: `docker compose run --rm --no-deps dev uv add <name>`, then `make build`

## Conventions

- Never install dependencies on the host. No `uv run`, `uv sync` or pip outside a container (CI is the exception).
- Python 3.11+, uv inside the container, never pip.
- `sim/` is the simulator, `dbt/` the KPI models, `app/` the API, agent and page, `tests/` all tests.
- The agent reads as `agent_ro` (the `kpi` schema only). Approved messages are written as `outbox_writer`. Never give the app the admin DSN.
- Anything that sends goes behind the LangGraph interrupt in `app/sortdesk_app/agent.py`.
- Every agent tool takes an `as_of` time and reads nothing after it.
- Data is simulated: say so wherever it is shown or sent.
- User-facing text is Thai. Code, comments and commit messages are English.
- Commit straight to main with short plain messages.

## Gotchas

- Times are `timestamptz`, shown in Asia/Bangkok. A datetime without a zone sent to the API is read as Bangkok time.
- `ops.outbound_trip.status` is the final status. Keep it out of `kpi`, which answers "as of" a time.
- Reloading data drops `kpi`; run `make kpi` afterwards.
- The same seed with a different `--days` gives different numbers for the same moment, so compare loads of equal length.
- `db/init/` runs on a new database volume and again on every data load, so keep it idempotent.
- Docker publishes PostgreSQL on 5433, not 5432.
- Tests marked `db` skip themselves when the database or `kpi` tables are missing, so a green run can leave them out. Look for skips.
- Paused approvals are held in memory; restarting the app (or editing `app/`) forgets them.
- Keep secrets in `.env` (git-ignored). Put every new setting in `.env.example` too.
