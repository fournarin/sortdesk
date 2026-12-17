#!/bin/sh
# Prints the webhook URL to paste into the LINE Developers Console, once the quick tunnel
# started by `make line` has an address. The address changes every time the tunnel starts.
for _ in $(seq 30); do
  url=$(docker compose logs tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1)
  if [ -n "$url" ]; then
    echo "LINE webhook URL: $url/webhook/line"
    echo "n8n editor:       http://localhost:${N8N_PORT:-5678}"
    exit 0
  fi
  sleep 2
done
echo "The tunnel has no address yet; see: docker compose logs tunnel" >&2
exit 1
