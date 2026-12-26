#!/bin/sh
# Smoke test: start the image on a small jurisdiction, wait for /healthz, then run the MCP
# initialize + tools/list handshake over Streamable HTTP and require the global-law tools.
#   tests/smoke.sh <image>
set -eu
IMAGE="$1"
NAME="glmcp-smoke-$$"
# The Sentencing Guidelines are named too: once upstream lists them the overlay is skipped, so only the name serves them.
# MCP_PROXY_AUTH_TOKEN is passed empty, as Unraid does for an unset template variable.
docker run -d --name "$NAME" -p 18096:8096 -e MCP_PROXY_AUTH_TOKEN= -e JURISDICTIONS="puerto-rico united-states/federal/sentencing-guidelines" -e ALLOWED_HOSTS="127.0.0.1:18096 localhost:18096" "$IMAGE" >/dev/null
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

# Only the configured jurisdiction is served.
# shellcheck disable=SC2086
curl -sS $H -H "mcp-session-id: $sid" http://127.0.0.1:18096/mcp \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_jurisdictions","arguments":{}}}' > /tmp/jur.out
# The tool also names corpora that are not checked out, so check the served list itself.
python3 - /tmp/jur.out <<'PY'
import json, sys
raw = open(sys.argv[1]).read()
data = [l[5:] for l in raw.splitlines() if l.startswith("data:")] or [raw]
served = [c["path"] for c in json.loads(data[-1])["result"]["structuredContent"]["corpora"]]
# Upstream nests Puerto Rico under united-states/ (united-states/puerto-rico/acts); accept either layout. The overlay
# corpus (U.S. Sentencing Guidelines) is configured by default and must be served as well.
overlay = "united-states/federal/sentencing-guidelines"
outside = [p for p in served if "puerto-rico" not in p.split("/") and p != overlay]
if not served or outside:
    sys.exit(f"served corpora {served}; outside the configured set: {outside}")
if overlay not in served:
    sys.exit(f"overlay corpus {overlay} is not served: {served}")
print(f"list_jurisdictions serves only the configured jurisdiction: {', '.join(served)}")
PY

# A restart reuses the checkout: no clone and no corpus download.
docker restart "$NAME" >/dev/null
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
i=0
until curl -fsS http://127.0.0.1:18096/healthz >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "not healthy after restart"; exit 1; }
  sleep 2
done
logs=$(docker logs --since "$since" "$NAME" 2>&1)
if printf '%s' "$logs" | grep -q -E 'cloning|Checking out '; then echo "restart downloaded again:"; printf '%s\n' "$logs" | head -20; exit 1; fi
printf '%s' "$logs" | grep -q 'Already checked out' || { echo "restart did not report the existing checkout"; printf '%s\n' "$logs" | head -20; exit 1; }
echo "restart reused the checkout (healthy in about $((i * 2)) s, nothing downloaded)"

# A mounted checkout is often owned by another user (copied from another machine); git must still read it.
docker exec "$NAME" sh -c 'chown -R 4321:4321 /data/global-law && cd /data/global-law && git rev-parse --short HEAD' \
  || { echo "git cannot read a checkout owned by another user"; exit 1; }
echo "git reads a checkout owned by another user"
# The server itself (started by mcp-proxy, which does not pass the container environment) must read it too.
# shellcheck disable=SC2086
sid=$(curl -sS -D - -o /dev/null $H http://127.0.0.1:18096/mcp \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}' \
  | tr -d '\r' | awk -F': ' 'tolower($1)=="mcp-session-id"{print $2}')
# shellcheck disable=SC2086
curl -sS -o /dev/null $H -H "mcp-session-id: $sid" http://127.0.0.1:18096/mcp -d '{"jsonrpc":"2.0","method":"notifications/initialized"}'
# shellcheck disable=SC2086
curl -sS $H -H "mcp-session-id: $sid" http://127.0.0.1:18096/mcp \
  -d '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"list_jurisdictions","arguments":{}}}' > /tmp/jur2.out
if grep -q '"isError": *true' /tmp/jur2.out || ! grep -q 'puerto-rico/' /tmp/jur2.out; then
  echo "server cannot read a checkout owned by another user:"; head -c 1000 /tmp/jur2.out; exit 1
fi
echo "server reads a checkout owned by another user"
