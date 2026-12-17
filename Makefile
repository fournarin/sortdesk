# Everything runs in containers; the host only needs Docker.
RUN = docker compose run --rm dev
DEMO_DAYS ?= 14

WEB = docker compose run --rm web

.PHONY: web web-check build db data data-small data-demo kpi app demo demo-db demo-indexes down lint test check eval

build:         ## the image with all Python dependencies
	docker compose build dev

db:            ## start PostgreSQL (localhost:5433)
	docker compose up -d --wait db

data: db       ## simulate 28 days and load them
	$(RUN) python -m sortdesk_sim --days 28

data-small: db ## 7 days, for a quick look (does not reach 13 Dec)
	$(RUN) python -m sortdesk_sim --days 7

data-demo: db  ## up to the demo scene on 13 Dec
	$(RUN) python -m sortdesk_sim --days $(DEMO_DAYS)

kpi: db        ## build and test the dbt models in the kpi schema
	docker compose run --rm --workdir /work/dbt dev dbt build --profiles-dir .

web:           ## build the page (Next.js, exported to web/out)
	$(WEB) sh -c "[ -d node_modules ] || npm ci; npm run build"

web-check:     ## type check and lint the page
	$(WEB) sh -c "[ -d node_modules ] || npm ci; npx tsc --noEmit && npx eslint ."

app: db web    ## the API and page on http://localhost:8000
	docker compose up app

demo: build data-demo kpi web  ## everything from nothing, then leave the page running
	docker compose up -d app
	@echo "sortdesk (simulated data): http://localhost:8000"

demo-db: db    ## copy the KPI data to the online demo's database (docs/deploy.md)
	sh deploy/load-demo-db.sh

line-db: db    ## a schema for n8n in the demo database, for sortdesk-line on Render
	sh deploy/create-line-db.sh

demo-indexes: db  ## add the lookup indexes to a demo database copied before they existed
	sh deploy/add-demo-indexes.sh

line: db web   ## the app, n8n and a tunnel for LINE (needs the LINE values in .env)
	docker compose --profile line up -d --build app n8n tunnel
	@sh integrations/n8n/tunnel-url.sh

down:          ## stop the containers, keep the data
	docker compose --profile tools --profile line down

lint: web-check
	$(RUN) sh -c "ruff check . && mypy app"

test: web

	$(RUN) pytest -q

eval: db       ## the 30 questions against the real model (needs .env; uses quota)
	docker compose run --rm eval python evals/run.py

check: lint test
