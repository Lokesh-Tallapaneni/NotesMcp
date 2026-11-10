#!/usr/bin/env bash
# End-to-end check of the deployment files: builds the image, then exercises it the way an
# operator would. Used by CI (.github/workflows/ci.yml, job docker-smoke) and runnable locally:
#
#   deploy/smoke.sh            # image only
#   WITH_PROXY=1 deploy/smoke.sh   # also the compose stack behind Caddy (needs ports 80 and 443 free)
set -euo pipefail

cd "$(dirname "$0")/.."
IMAGE="${IMAGE:-notesmcp-smoke}"
VOLUME="nm-smoke-$$"
PORT="${PORT:-18765}"
KEY="smoke-master-key"
FAILED=0

pass() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; FAILED=1; }

expect_code() { # description expected curl-args...
  local desc="$1" want="$2"
  shift 2
  local got
  got="$(curl -sk -o /dev/null -w '%{http_code}' "$@" || true)"
  if [ "$got" = "$want" ]; then pass "$desc ($got)"; else fail "$desc: wanted $want, got $got"; fi
}

cleanup() {
  docker rm -f "nm-smoke-$$" >/dev/null 2>&1 || true
  docker volume rm "$VOLUME" >/dev/null 2>&1 || true
  if [ "${WITH_PROXY:-0}" = "1" ]; then
    (cd deploy && docker compose down -v >/dev/null 2>&1 || true; rm -f .env)
  fi
}
trap cleanup EXIT

docker build -q -f deploy/Dockerfile -t "$IMAGE" . >/dev/null
pass "image builds"

# 1. A public bind with no API key must be refused with a clean, non-zero exit.
set +e
REFUSAL="$(docker run --rm -e NOTESMCP_MASTER_KEY="$KEY" -v "$VOLUME:/data" "$IMAGE" \
  timeout 90 notesmcp --web 2>&1)"
STATUS=$?
set -e
if [ "$STATUS" -eq 1 ] && echo "$REFUSAL" | grep -q "refusing to listen" \
  && ! echo "$REFUSAL" | grep -q Traceback; then
  pass "refuses a public bind until a key exists (exit 1, no traceback)"
else
  fail "public bind refusal: exit=$STATUS output=$REFUSAL"
fi

# 2. Mint a write key, start the server.
TOKEN="$(docker run --rm -e NOTESMCP_MASTER_KEY="$KEY" -v "$VOLUME:/data" "$IMAGE" \
  notesmcp --mint-key smoke --scope write 2>/dev/null | tail -1)"
case "$TOKEN" in nmcp_*) pass "mints a key" ;; *) fail "mint-key output: $TOKEN" ;; esac

docker run -d --name "nm-smoke-$$" -p "$PORT:8765" -e NOTESMCP_MASTER_KEY="$KEY" \
  -e NOTESMCP_SOURCES=local -e NOTESMCP_MCP_TOOLSET=core -v "$VOLUME:/data" "$IMAGE" >/dev/null
for _ in $(seq 1 60); do curl -sf -o /dev/null "http://127.0.0.1:$PORT/healthz" && break; sleep 1; done

BASE="http://127.0.0.1:$PORT"
AUTH="Authorization: Bearer $TOKEN"
expect_code "healthz needs no key" 200 "$BASE/healthz"
expect_code "readyz needs no key" 200 "$BASE/readyz"
expect_code "api without a key is rejected" 401 "$BASE/api/sources"
expect_code "api with a write key" 200 -H "$AUTH" "$BASE/api/sources"
expect_code "write key can create" 200 -X POST -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"title":"docker smoke"}' "$BASE/api/items"
expect_code "write key cannot sync (admin only)" 403 -X POST -H "$AUTH" \
  -H 'Content-Type: application/json' -d '{"source":"local"}' "$BASE/api/sync"
expect_code "metrics without a key" 401 "$BASE/metrics"
expect_code "metrics with a key" 200 -H "$AUTH" "$BASE/metrics"

TOOLS="$(curl -s -X POST "$BASE/mcp" -H "$AUTH" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | grep -o '"name":"[a-z_]*"' | wc -l)"
if [ "$TOOLS" -ge 15 ] && [ "$TOOLS" -le 25 ]; then pass "core toolset publishes $TOOLS tools"
else fail "core toolset published $TOOLS tools"; fi

HEALTH="$(docker inspect --format '{{.State.Health.Status}}' "nm-smoke-$$")"
for _ in $(seq 1 12); do
  [ "$HEALTH" = "healthy" ] && break
  sleep 5
  HEALTH="$(docker inspect --format '{{.State.Health.Status}}' "nm-smoke-$$")"
done
if [ "$HEALTH" = "healthy" ]; then pass "container healthcheck is healthy"; else fail "healthcheck: $HEALTH"; fi

# 3. Restarting with an open event stream must finish quickly.
(curl -s -N -H "$AUTH" "$BASE/api/events" >/dev/null 2>&1 &)
sleep 2
START=$(date +%s)
docker stop "nm-smoke-$$" >/dev/null
ELAPSED=$(( $(date +%s) - START ))
if [ "$ELAPSED" -le 8 ]; then pass "stops in ${ELAPSED}s with an open stream"; else fail "stop took ${ELAPSED}s"; fi

# 4. Optional: the compose stack behind Caddy.
if [ "${WITH_PROXY:-0}" = "1" ]; then
  (
    cd deploy
    printf 'DOMAIN=localhost\nNOTESMCP_SOURCES=local\nNOTESMCP_MASTER_KEY=%s\n' "$KEY" > .env
    PTOKEN="$(docker compose run --rm notesmcp notesmcp --mint-key proxy --scope write 2>/dev/null | tail -1)"
    docker compose up -d >/dev/null 2>&1
    # -f: a 502 from Caddy while the app is still starting must not count as ready.
    for _ in $(seq 1 60); do curl -skf -o /dev/null https://localhost/healthz && break; sleep 2; done
    expect_code "via Caddy: healthz" 200 https://localhost/healthz
    expect_code "via Caddy: no key is rejected" 401 https://localhost/api/sources
    expect_code "via Caddy: spoofed X-Forwarded-For is still rejected" 401 \
      -H 'X-Forwarded-For: 127.0.0.1' https://localhost/api/sources
    expect_code "via Caddy: valid key" 200 -H "Authorization: Bearer $PTOKEN" \
      https://localhost/api/sources
    [ "$FAILED" -eq 0 ] || exit 1
  ) || FAILED=1
fi

exit "$FAILED"
