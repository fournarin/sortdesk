DSN ?= postgresql://postgres:postgres@localhost:5432/sortdesk

.PHONY: db data data-small kpi test

db:            ## start PostgreSQL
	docker compose up -d --wait db

data: db       ## simulate 28 days (~3M parcels, ~18M scans) and load them
	PYTHONPATH=sim uv run python -m sortdesk_sim --days 28 --dsn $(DSN)

data-small: db ## 7 days, for a quick look
	PYTHONPATH=sim uv run python -m sortdesk_sim --days 7 --dsn $(DSN)

kpi:           ## build dbt models and run their tests
	cd transform && DBT_SEND_ANONYMOUS_USAGE_STATS=false uv run dbt build --profiles-dir .

test:
	uv run pytest -q
