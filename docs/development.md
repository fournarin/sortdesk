# Development notes

What to build and why: SPEC.md. Tech choices: docs/adr/.

## Commands

- `make data-small` / `make data`: start Postgres in Docker and load 7 / 28 simulated days
- `make kpi`: build and test the dbt models (schema `mart`)
- `make app`: API and page on http://localhost:8000
- `make check`: ruff, mypy and pytest. Run it before every commit.
- One test: `uv run pytest tests/test_app.py -q -k <name>`

## Conventions

- Python 3.11+, uv for everything. Add packages with `uv add`, never pip.
- `sim/` is the simulator, `dbt/` the KPI models, `app/` the API, agent and page, `tests/` all tests.
- The app connects only as `agent_ro` (AGENT_DSN). It is read-only and cannot see the `truth` schema. Never give the app the admin DSN.
- Every agent tool takes an `as_of` time and reads nothing after it.
- User-facing text is Thai. Code, comments and commit messages are English.
- Commit straight to main with short plain messages.

## Gotchas

- Times are `timestamptz`, shown in Asia/Bangkok. A datetime without a zone sent to the API is read as Bangkok time.
- `ops.outbound_trip.status` is the final status. Don't use it in anything that answers "as of" a time.
- dbt reads PG* variables; defaults match docker-compose.yml. Run it from `dbt/` with `--profiles-dir .`.
- Tests marked `db` skip themselves when the database or the `mart` tables are missing, so a green run without Docker doesn't cover them.
- Keep secrets in `.env` (git-ignored). Put every new setting in `.env.example` too.
