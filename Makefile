DSN ?= postgresql://postgres:postgres@localhost:5432/sortdesk

.PHONY: db data data-small test

db:            ## start PostgreSQL
	docker compose up -d --wait db

data: db       ## simulate 28 days (~3M parcels, ~18M scans) and load them
	PYTHONPATH=sim uv run python -m sortdesk_sim --days 28 --dsn $(DSN)

data-small: db ## 7 days, for a quick look
	PYTHONPATH=sim uv run python -m sortdesk_sim --days 7 --dsn $(DSN)

test:
	uv run pytest -q
