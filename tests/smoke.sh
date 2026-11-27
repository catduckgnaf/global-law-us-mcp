#!/bin/sh
# Smoke test: start the image on a small jurisdiction, wait for /healthz, then run the MCP
# initialize + tools/list handshake over Streamable HTTP and require the global-law tools.
#   tests/smoke.sh <image>
set -eu
IMAGE="$1"
NAME="glmcp-smoke-$$"
docker run -d --name "$NAME" -p 18096:8096 -e JURISDICTIONS="puerto-rico" -e ALLOWED_HOSTS="127.0.0.1:18096 localhost:18096" "$IMAGE" >/dev/null
trap 'docker logs "$NAME" | tail -40; docker rm -f "$NAME" >/dev/null 2>&1' EXIT

i=0
until curl -fsS http://127.0.0.1:18096/healthz >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -lt 180 ] || { echo "server did not become healthy"; exit 1; }
  sleep 5
done
echo "healthy after about $((i * 5)) s"

H='-H Content-Type:application/json -H Accept:application/json,text/event-stream'
# shellcheck disable=SC2086
sid=$(curl -sS -D - -o /tmp/init.out $H http://127.0.0.1:18096/mcp \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}' \
  | tr -d '\r' | awk -F': ' 'tolower($1)=="mcp-session-id"{print $2}')
[ -n "$sid" ] || { echo "no mcp-session-id"; cat /tmp/init.out; exit 1; }
# shellcheck disable=SC2086
curl -sS -o /dev/null $H -H "mcp-session-id: $sid" http://127.0.0.1:18096/mcp -d '{"jsonrpc":"2.0","method":"notifications/initialized"}'
# shellcheck disable=SC2086
curl -sS $H -H "mcp-session-id: $sid" http://127.0.0.1:18096/mcp -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' > /tmp/tools.out
for t in search_law read_law list_jurisdictions; do
  grep -q "\"$t\"" /tmp/tools.out || { echo "tool $t missing"; head -c 2000 /tmp/tools.out; exit 1; }
done
echo "tools/list returned $(grep -o '"name": *"[a-z_]*"' /tmp/tools.out | wc -l) names, including search_law, read_law, list_jurisdictions"

# A mounted checkout is often owned by another user (copied from another machine); git must still read it.
docker exec "$NAME" sh -c 'chown -R 4321:4321 /data/global-law && cd /data/global-law && git rev-parse --short HEAD' \
  || { echo "git cannot read a checkout owned by another user"; exit 1; }
echo "git reads a checkout owned by another user"
