# 1. Python and uv for everything except the final web UI

Status: accepted (my call, Dec 2026)

The simulator, dbt and the agent libraries are Python, and the simulator already uses
uv. One language and one package tool keeps the setup to `uv sync`. Lint with ruff,
types with mypy (on `app/` first), tests with pytest.

Rejected: TypeScript end to end. dbt has no TypeScript equivalent and the simulator is
already written.
