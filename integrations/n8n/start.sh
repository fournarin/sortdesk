#!/bin/sh
# Starts n8n with the sortdesk workflows from this folder.
#
# The JSON files are the source of truth. A workflow is imported again only when its file
# changed (meta.sortdeskVersion), so the alerts keep their memory of what they already sent
# across restarts. SORTDESK_IMPORT_WORKFLOWS=always re-imports every start, never skips it.
set -e

dir="${SORTDESK_WORKFLOWS_DIR:-/opt/sortdesk/workflows}"
work="$(mktemp -d)"

# Render gives the port to listen on and the public address; n8n needs the address to
# build its webhook URLs.
if [ -n "$PORT" ] && [ -z "$N8N_PORT" ]; then export N8N_PORT="$PORT"; fi
if [ -n "$RENDER_EXTERNAL_URL" ] && [ -z "$WEBHOOK_URL" ]; then export WEBHOOK_URL="$RENDER_EXTERNAL_URL/"; fi

# n8n's own data goes to Postgres when SORTDESK_N8N_DATABASE_URL is set (make line-db),
# otherwise to SQLite in /home/node/.n8n. One connection string is easier to paste than six.
if [ -n "${SORTDESK_N8N_DATABASE_URL:-}" ]; then
  # without the same key on every start, n8n can't read what it stored there before
  if [ -z "${N8N_ENCRYPTION_KEY:-}" ]; then
    echo "Set N8N_ENCRYPTION_KEY too (any long random string, kept the same from now on)." >&2
    exit 1
  fi
  eval "$(node -e '
    const u = new URL(process.env.SORTDESK_N8N_DATABASE_URL);
    const q = (v) => "\x27" + String(v).replace(/\x27/g, "\x27\\\x27\x27") + "\x27";
    const ssl = /^(require|verify-ca|verify-full)$/.test(u.searchParams.get("sslmode") || "");
    const env = {
      DB_TYPE: "postgresdb",
      DB_POSTGRESDB_HOST: u.hostname,
      DB_POSTGRESDB_PORT: u.port || "5432",
      DB_POSTGRESDB_DATABASE: decodeURIComponent(u.pathname.slice(1)),
      DB_POSTGRESDB_USER: decodeURIComponent(u.username),
      DB_POSTGRESDB_PASSWORD: decodeURIComponent(u.password),
      DB_POSTGRESDB_SCHEMA: "n8n",
      DB_POSTGRESDB_SSL_ENABLED: String(ssl),
    };
    for (const [k, v] of Object.entries(env)) console.log(`export ${k}=${q(v)}`);
  ')"
  unset SORTDESK_N8N_DATABASE_URL
fi

# The first person to open a fresh n8n becomes its owner. On a public address that could be
# anyone, so the owner is set here: SORTDESK_N8N_OWNER_EMAIL and _PASSWORD if given,
# otherwise an account with a random password nobody knows (the workflows still run).
n8n_dir="$(dirname "$(readlink -f "$(command -v n8n)")")/.."
export N8N_INSTANCE_OWNER_MANAGED_BY_ENV=true
export N8N_INSTANCE_OWNER_EMAIL="${SORTDESK_N8N_OWNER_EMAIL:-owner@sortdesk.invalid}"
export N8N_INSTANCE_OWNER_FIRST_NAME="${N8N_INSTANCE_OWNER_FIRST_NAME:-sortdesk}"
export N8N_INSTANCE_OWNER_LAST_NAME="${N8N_INSTANCE_OWNER_LAST_NAME:-bot}"
N8N_INSTANCE_OWNER_PASSWORD_HASH="$(N8N_DIR="$n8n_dir" node -e '
  const bcrypt = require(require.resolve("bcryptjs", { paths: [process.env.N8N_DIR] }));
  const password = process.env.SORTDESK_N8N_OWNER_PASSWORD || require("crypto").randomBytes(32).toString("base64");
  process.stdout.write(bcrypt.hashSync(password, 10));
')"
export N8N_INSTANCE_OWNER_PASSWORD_HASH
unset SORTDESK_N8N_OWNER_PASSWORD

case "${SORTDESK_IMPORT_WORKFLOWS:-changed}" in
  never) ;;
  *)
    # n8n waits forever, saying nothing, when it can't set up its database; don't let it
    if ! timeout -s KILL 180 n8n export:workflow --all --output="$work/current.json" >"$work/export.log" 2>&1; then
      if [ "$?" -ge 124 ]; then
        echo "n8n could not get its database ready in 3 minutes. Check SORTDESK_N8N_DATABASE_URL." >&2
        exit 1
      fi
      echo "[]" > "$work/current.json"
    fi
    ids="$(node /opt/sortdesk/changed-workflows.mjs "$dir" "$work/current.json" "$work/import" "${SORTDESK_IMPORT_WORKFLOWS:-changed}")"
    if [ -n "$ids" ]; then
      n8n import:workflow --separate --input="$work/import"
      for id in $ids; do n8n publish:workflow --id="$id"; done
    else
      echo "sortdesk workflows are up to date"
    fi
    ;;
esac
rm -rf -- "${work:?}"

exec n8n start
