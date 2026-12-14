DSN ?= postgresql://postgres:postgres@localhost:5432/sortdesk

.PHONY: db data data-small kpi app lint test check

db:            ## start PostgreSQL
	docker compose up -d --wait db

data: db       ## simulate 28 days (~3M parcels, ~18M scans) and load them
	PYTHONPATH=sim uv run python -m sortdesk_sim --days 28 --dsn $(DSN)

data-small: db ## 7 days, for a quick look
	PYTHONPATH=sim uv run python -m sortdesk_sim --days 7 --dsn $(DSN)

kpi:           ## build and test the dbt models in the mart schema
	cd dbt && uv run --group dbt dbt build --profiles-dir .

app:           ## the API and page on http://localhost:8000
	PYTHONPATH=app uv run uvicorn sortdesk_app.api:app --reload

lint:
	uv run ruff check .
	uv run mypy app

test:
	uv run pytest -q

check: lint test
