# The online demo

The demo is the same page and API as `make app`, with simulated data, on two free plans
that need no card:

| part | where | free plan |
| --- | --- | --- |
| page and API | Render web service, Singapore, from `render.yaml` and `deploy/Dockerfile` | 512 MB, sleeps after 15 idle minutes, about a minute to wake |
| database | Neon, Singapore | 1 GB per project, sleeps after 5 idle minutes |
| model | Gemini, the key you already use | the free quota of that key |
| LINE bot (optional) | Render web service `sortdesk-line`, n8n in `integrations/n8n` | same as the page and API; its data in a schema of the same Neon database |

Hugging Face Spaces was considered first, but users on its forum report that since July 2026
new free accounts can host only static Spaces. Fly, Railway and Cloud Run want a card.

## What is online and what is not

Only the `kpi` and `app` schemas are copied, about 200 MB: they are all the app's roles can
read. The raw scans, the answer key (`truth`) and the dbt marts stay on your machine, and
there is no `eval_ro` role online. The two roles get long random passwords instead of the
local ones, keep their 5 s limit, and `agent_ro` stays read-only.

Visitors share one Gemini key, so the demo sets three limits (in `render.yaml`):

- `SORTDESK_MODEL_ASKS_PER_HOUR=10`: questions one visitor (by IP) may send to the model in an hour
- `SORTDESK_MODEL_ASKS_PER_DAY=300`: questions all visitors may send in a Bangkok day
- `SORTDESK_OUTBOX_KEEP_MINUTES=30`: a confirmed message, and the move in it, is removed after
  30 minutes, so one visitor's moves do not stay on the floor for the next

Over a limit the question is still answered, from the fixed query, with a note that says
why. The counts are kept in memory, so they start again when the service wakes; Gemini's
own daily quota is the last limit, and the app already falls back when it runs out.
The outbox is a table: approved messages are not sent anywhere. The LINE bot is a separate
service, `sortdesk-line`; its setup is in the README's LINE section.

## Setting it up

1. **Neon.** Sign up, create a project in AWS Asia Pacific (Singapore) with Postgres 17, and
   copy the connection string. Put it in `.env`:

   ```
   DEMO_DATABASE_URL=postgresql://...neon.tech/neondb?sslmode=require&channel_binding=require
   ```

2. **Data.** With the 14-day data loaded locally (`make data-demo kpi`):

   ```bash
   make demo-db
   ```

   It copies the two schemas, sets the roles up with `deploy/setup-roles.sql`, checks the
   truck count on both sides and writes `AGENT_DSN` and `OUTBOX_DSN` for those roles to
   `deploy/render.env` (git-ignored). Running it again replaces the data and the passwords,
   so paste the new lines into Render afterwards. A database copied before the
   `parcel_progress` indexes existed gets them with `make demo-indexes`, which keeps the data
   and the passwords.

3. **Render.** Sign up with GitHub, then New > Blueprint, pick this repository and apply
   `render.yaml`. It asks for three values: `GEMINI_API_KEY`, and the two lines from
   `deploy/render.env`. The service is built from `deploy/Dockerfile` and deploys again on
   every push to `main`.

4. Open the service's address and check `/api/health` shows the data range.

## Running the demo image locally

```bash
docker build -f deploy/Dockerfile -t sortdesk-demo .
docker run --rm -p 127.0.0.1:10000:10000 --env-file deploy/render.env \
  -e SORTDESK_MODEL_ASKS_PER_HOUR=2 sortdesk-demo
```
