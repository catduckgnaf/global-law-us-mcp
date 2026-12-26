#!/bin/sh
# Prepare the U.S.-only global-law checkout, serve it over Streamable HTTP (and SSE) through mcp-proxy,
# and keep it current: about a minute after each start, then every UPDATE_INTERVAL_HOURS, the checkout follows
# upstream main, and the server restarts when anything moved. UPDATE_INTERVAL_HOURS=0 disables updates.
set -u

PORT="${PORT:-8096}"
INTERVAL_H="${UPDATE_INTERVAL_HOURS:-24}"
CLONE="${GLOBAL_LAW_DIR:-/data/global-law}"
PID=""

log() { echo "[global-law-us] $*"; }

# Unraid passes every template variable, so an unset token arrives as MCP_PROXY_AUTH_TOKEN="".
# mcp-proxy 0.15 treats an empty string as a token and refuses to start; empty means "no auth".
if [ -z "${MCP_PROXY_AUTH_TOKEN:-}" ]; then unset MCP_PROXY_AUTH_TOKEN; fi

python3 /app/update.py init || { log "initial checkout failed"; exit 1; }

hosts=""
for h in ${ALLOWED_HOSTS:-}; do hosts="$hosts --allowed-host $h"; done
[ -n "$hosts" ] || log "ALLOWED_HOSTS is empty: clients must use localhost:$PORT (set it to the host:port clients use)"

start() {
  # shellcheck disable=SC2086
  mcp-proxy --host 0.0.0.0 --port "$PORT" $hosts --cwd "$CLONE" --env HOME /tmp \
    --env PYTHONDONTWRITEBYTECODE 1 \
    --env GIT_CONFIG_COUNT 1 --env GIT_CONFIG_KEY_0 safe.directory --env GIT_CONFIG_VALUE_0 '*' \
    -- sh "$CLONE/tools/mcp.sh" &
  PID=$!
  log "serving on :$PORT (mcp-proxy pid $PID): Streamable HTTP at /mcp, SSE at /sse"
}

stop() { [ -n "$PID" ] && kill "$PID" 2>/dev/null && wait "$PID" 2>/dev/null; PID=""; }
trap 'stop; exit 0' TERM INT

start

if [ "$INTERVAL_H" -le 0 ] 2>/dev/null; then
  log "updates disabled"
  wait "$PID"; exit $?
fi

interval=$((INTERVAL_H * 3600))
delay=60  # first update: soon after start, so a restarted container does not wait a full interval
while :; do
  waited=0
  while [ "$waited" -lt "$delay" ]; do
    if ! kill -0 "$PID" 2>/dev/null; then
      wait "$PID"; rc=$?
      log "mcp-proxy exited ($rc)"; exit "$rc"
    fi
    sleep 60 & wait $!
    waited=$((waited + 60))
  done
  python3 /app/update.py update; rc=$?
  delay=$interval
  case "$rc" in
    0) ;;
    10) log "checkout moved; restarting the server"; stop; start ;;
    *) log "update failed ($rc); still serving the previous checkout" ;;
  esac
done
