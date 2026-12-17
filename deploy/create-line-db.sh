#!/bin/sh
# Makes a place for n8n's own data in the demo database: a login role and a schema, both
# named n8n, that the app's roles can't see. Writes n8n's connection string to
# deploy/line.env for the sortdesk-line service on Render. Run it with `make line-db`.
#
# n8n keeps the workflows and what the alerts already sent there; on Render's free plan the
# service's own disk is wiped every time it sleeps. Running it again only changes the
# password, so paste the new line into Render afterwards.
set -eu
cd "$(dirname "$0")/.."

url=${DEMO_DATABASE_URL:-}
if [ -z "$url" ] && [ -f .env ]; then
  url=$(grep -E '^DEMO_DATABASE_URL=' .env | tail -n 1 | cut -d= -f2- | sed -e "s/^[\"']//" -e "s/[\"']\$//")
fi
case "$url" in
  postgres://*@* | postgresql://*@*) ;;
  *) echo "Put DEMO_DATABASE_URL=postgresql://... in .env first (the connection string from Neon)." >&2; exit 1 ;;
esac

db="docker compose exec -T db"
# n8n keeps its connections open, so it gets Neon's direct address, not the pooled one
direct=$(printf '%s' "$url" | sed -E 's#-pooler\.#.#')
pw=$($db sh -c 'head -c 24 /dev/urandom | od -An -tx1 | tr -d " \n"')

$db psql "$direct" -v ON_ERROR_STOP=1 -q -v pw="$pw" <<'SQL'
select 'create role n8n login' where not exists (select from pg_roles where rolname = 'n8n') \gexec
select format('alter role n8n password %L', :'pw') \gexec
create schema if not exists n8n authorization n8n;
-- n8n runs `create schema if not exists` at every start, which needs this even when it exists
select format('grant create on database %I to n8n', current_database()) \gexec
alter role n8n set search_path = n8n;
SQL

as_n8n=$(printf '%s' "$direct" | sed -E "s#^(postgres(ql)?://)[^@/]*@#\\1n8n:$pw@#")
umask 077
echo "SORTDESK_N8N_DATABASE_URL=$as_n8n" > deploy/line.env

echo "Done. n8n's connection string is in deploy/line.env (git-ignored)."
echo "Paste it into Render: the sortdesk-line service > Environment > Add from .env, then save."
