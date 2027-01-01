#!/usr/bin/env bash
# End-to-end check of the deployment files: builds the image, then exercises it the way an
# operator would. Used by CI (.github/workflows/ci.yml, job docker-smoke) and runnable locally:
#
#   deploy/smoke.sh            # image only
#   WITH_PROXY=1 deploy/smoke.sh   # also the compose stack behind Caddy (needs ports 80 and 443 free)
#   WITH_NGINX=1 deploy/smoke.sh   # also deploy/nginx.conf.example in front of the image
#   LONG_POLL=1  deploy/smoke.sh   # also a full 60 s agent_recv poll through each proxy tested
#   WITH_POSTGRES=1 deploy/smoke.sh  # the image checks on a Postgres 16 container, not the file
#   NOTESMCP_DATABASE_URL=postgresql://... deploy/smoke.sh  # the image checks on that database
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
  if [ "$got" = "$want" ]; then pass "$desc ($got)"
  elif [ "$got" = "404" ]; then fail "$desc: unexpected 404 (route missing or moved), wanted $want"
  else fail "$desc: wanted $want, got $got"; fi
}

routes_exist() { # base auth-header path...: every route the checks below use must exist.
  # Sent with a valid key: without one the API gate answers 401 before routing, hiding a 404.
  local base="$1" auth="$2" path got
  shift 2
  for path in "$@"; do
    got="$(curl -sk -o /dev/null -m 5 -w '%{http_code}' -H "$auth" "$base$path" || true)"
    # 405 means the route exists but wants another method; 404 means a stale path.
    if [ "$got" = "404" ]; then fail "route $path answers 404"; else pass "route $path exists ($got)"; fi
  done
}

long_poll() { # description url token: a 60 s agent_recv must come back 200, never a proxy 504
  local desc="$1" url="$2" token="$3" out code secs
  out="$(curl -sk -m 100 -o /dev/null -w '%{http_code} %{time_total}' -X POST     -H "Authorization: Bearer $token" -H 'Content-Type: application/json'     -d '{"wait_secs":60}' "$url/api/v1/messages/receive" || true)"
  code="${out%% *}"
  secs="${out##* }"
  secs="${secs%%.*}"
  if [ "$code" = "200" ] && [ "${secs:-0}" -ge 55 ]; then pass "$desc (200 after ${secs}s)"
  else fail "$desc: got '$out'"; fi
}

cleanup() {
  docker rm -f "nm-pg-$$" >/dev/null 2>&1 || true
  docker network rm "nm-smoke-pg-$$" >/dev/null 2>&1 || true
  docker rm -f "nm-nginx-$$" "nm-app-$$" >/dev/null 2>&1 || true
  docker network rm "nm-smoke-net-$$" >/dev/null 2>&1 || true
  rm -rf deploy/.smoke-nginx
  docker rm -f "nm-smoke-$$" >/dev/null 2>&1 || true
  docker volume rm "$VOLUME" >/dev/null 2>&1 || true
  if [ "${WITH_PROXY:-0}" = "1" ]; then
    (cd deploy && docker compose down -v >/dev/null 2>&1 || true; rm -f .env)
  fi
}
trap cleanup EXIT

docker build -q -f deploy/Dockerfile -t "$IMAGE" . >/dev/null
pass "image builds"

# The database the image checks run on: the volume's SQLite file unless a Postgres URL is given.
DB=()
if [ "${WITH_POSTGRES:-0}" = "1" ]; then
  docker network create "nm-smoke-pg-$$" >/dev/null
  docker run -d --name "nm-pg-$$" --network "nm-smoke-pg-$$" -e POSTGRES_PASSWORD=smoke \
    postgres:16-alpine >/dev/null
  for _ in $(seq 1 30); do
    docker exec "nm-pg-$$" pg_isready -q -U postgres >/dev/null 2>&1 && break
    sleep 1
  done
  NOTESMCP_DATABASE_URL="postgresql://postgres:smoke@nm-pg-$$:5432/postgres"
  DB=(--network "nm-smoke-pg-$$")
fi
if [ -n "${NOTESMCP_DATABASE_URL:-}" ]; then
  DB+=(-e "NOTESMCP_DATABASE_URL=$NOTESMCP_DATABASE_URL")
  pass "image checks run on Postgres"
fi

# 1. A public bind with no API key must be refused with a clean, non-zero exit.
set +e
REFUSAL="$(docker run --rm "${DB[@]}" -e NOTESMCP_MASTER_KEY="$KEY" -v "$VOLUME:/data" "$IMAGE" \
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
TOKEN="$(docker run --rm "${DB[@]}" -e NOTESMCP_MASTER_KEY="$KEY" -v "$VOLUME:/data" "$IMAGE" \
  notesmcp --mint-key smoke --scope write 2>/dev/null | tail -1)"
case "$TOKEN" in nmcp_*) pass "mints a key" ;; *) fail "mint-key output: $TOKEN" ;; esac

docker run -d --name "nm-smoke-$$" "${DB[@]}" -p "$PORT:8765" -e NOTESMCP_MASTER_KEY="$KEY" \
  -e NOTESMCP_SOURCES=local -e NOTESMCP_MCP_TOOLSET=core -v "$VOLUME:/data" "$IMAGE" >/dev/null
for _ in $(seq 1 60); do curl -sf -o /dev/null "http://127.0.0.1:$PORT/healthz" && break; sleep 1; done

BASE="http://127.0.0.1:$PORT"
AUTH="Authorization: Bearer $TOKEN"
routes_exist "$BASE" "$AUTH" /healthz /readyz /metrics /api/v1/sources /api/v1/items   /api/v1/sources/sync /api/v1/messages/receive
expect_code "healthz needs no key" 200 "$BASE/healthz"
expect_code "readyz needs no key" 200 "$BASE/readyz"
expect_code "api without a key is rejected" 401 "$BASE/api/v1/sources"
expect_code "api with a write key" 200 -H "$AUTH" "$BASE/api/v1/sources"
expect_code "write key can create" 201 -X POST -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"title":"docker smoke"}' "$BASE/api/v1/items"
expect_code "write key cannot sync (admin only)" 403 -X POST -H "$AUTH" \
  -H 'Content-Type: application/json' -d '{"source":"local"}' "$BASE/api/v1/sources/sync"
expect_code "metrics without a key" 401 "$BASE/metrics"
if [ "${WITH_POSTGRES:-0}" = "1" ]; then
  STORED="$(docker exec "nm-pg-$$" psql -U postgres -tAc \
    "SELECT COUNT(*) FROM notesmcp.items WHERE title = 'docker smoke'" 2>&1 || true)"
  if [ "$STORED" = "1" ]; then pass "the new item is stored in Postgres"
  else fail "item in Postgres: $STORED"; fi
fi
expect_code "metrics with a key" 200 -H "$AUTH" "$BASE/metrics"

# The HTTP transport keeps MCP sessions: initialize first, then send its Mcp-Session-Id.
SESSION="$(curl -s -D - -o /dev/null -X POST "$BASE/mcp" -H "$AUTH" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"0"}}}' \
  | tr -d '\r' | awk -F': ' 'tolower($1)=="mcp-session-id"{print $2}')"
TOOLS="$(curl -s -X POST "$BASE/mcp" -H "$AUTH" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' -H "Mcp-Session-Id: $SESSION" \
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
(curl -s -N -H "$AUTH" "$BASE/api/v1/events" >/dev/null 2>&1 &)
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
    # Pulling the proxy image can fail for a moment; a stack that never starts says why.
    for try in 1 2 3; do
      UP="$(docker compose up -d 2>&1)" && break
      echo "compose up, try $try: $UP"
      # A proxy whose port was taken would start again without any port: make a new one.
      docker compose rm -sf caddy >/dev/null 2>&1 || true
      sleep 5
    done
    # -f: a 502 from Caddy while the app is still starting must not count as ready.
    for _ in $(seq 1 60); do curl -skf -o /dev/null https://localhost/healthz && break; sleep 2; done
    expect_code "via Caddy: healthz" 200 https://localhost/healthz
    expect_code "via Caddy: no key is rejected" 401 https://localhost/api/v1/sources
    expect_code "via Caddy: spoofed X-Forwarded-For is still rejected" 401 \
      -H 'X-Forwarded-For: 127.0.0.1' https://localhost/api/v1/sources
    expect_code "via Caddy: valid key" 200 -H "Authorization: Bearer $PTOKEN" \
      https://localhost/api/v1/sources
    if [ "${LONG_POLL:-0}" = "1" ]; then
      long_poll "via Caddy: 60 s agent_recv long-poll" https://localhost "$PTOKEN"
    fi
    [ "$FAILED" -eq 0 ] || exit 1
  ) || FAILED=1
  (cd deploy && docker compose down -v >/dev/null 2>&1 || true; rm -f .env)
fi

# 5. Optional: deploy/nginx.conf.example in front of the image (self-signed certificate).
if [ "${WITH_NGINX:-0}" = "1" ]; then
  NET="nm-smoke-net-$$"
  DIR="deploy/.smoke-nginx"
  mkdir -p "$DIR"
  # MSYS_NO_PATHCONV: Git Bash on Windows would otherwise rewrite "/CN=localhost" as a path.
  MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout "$DIR/key.pem"     -out "$DIR/cert.pem" -days 1 -subj "/CN=localhost" 2>/dev/null
  # The example, made runnable: real upstream name, our certificate, localhost.
  sed -e 's#127.0.0.1:8765#notesmcp:8765#g' \
    -e 's#server_name notes.example.com;#server_name localhost; ssl_certificate /certs/cert.pem; ssl_certificate_key /certs/key.pem;#' \
    deploy/nginx.conf.example > "$DIR/default.conf"
  docker network create --subnet 172.31.0.0/24 "$NET" >/dev/null
  NTOKEN="$(docker run --rm -e NOTESMCP_MASTER_KEY="$KEY" -v "$VOLUME:/data" "$IMAGE"     notesmcp --mint-key nginx-smoke --scope write 2>/dev/null | tail -1)"
  docker run -d --name "nm-app-$$" --network "$NET" --ip 172.31.0.3 --network-alias notesmcp     -e NOTESMCP_MASTER_KEY="$KEY" -e NOTESMCP_SOURCES=local -e NOTESMCP_TRUSTED_PROXIES=172.31.0.2     -v "$VOLUME:/data" "$IMAGE" >/dev/null
  # MSYS_NO_PATHCONV: keep Git Bash on Windows from rewriting the in-container mount paths.
  MSYS_NO_PATHCONV=1 docker run -d --name "nm-nginx-$$" --network "$NET" --ip 172.31.0.2 -p 18443:443     -v "$PWD/$DIR/cert.pem:/certs/cert.pem:ro" -v "$PWD/$DIR/key.pem:/certs/key.pem:ro"     -v "$PWD/$DIR/default.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine >/dev/null
  for _ in $(seq 1 60); do curl -skf -o /dev/null https://127.0.0.1:18443/healthz && break; sleep 2; done
  N="https://127.0.0.1:18443"
  curl -skf -o /dev/null "$N/healthz" || { echo "nginx logs:"; docker logs "nm-nginx-$$" 2>&1 | tail -15; }
  expect_code "via nginx: healthz" 200 "$N/healthz"
  expect_code "via nginx: no key is rejected" 401 "$N/api/v1/sources"
  expect_code "via nginx: spoofed X-Forwarded-For is still rejected" 401     -H 'X-Forwarded-For: 127.0.0.1' "$N/api/v1/sources"
  expect_code "via nginx: valid key" 200 -H "Authorization: Bearer $NTOKEN" "$N/api/v1/sources"
  # timeout ends the stream on purpose (exit 124), so the pipeline's status must not abort the script.
  SSE="$( { timeout 5 curl -sk -N -H "Authorization: Bearer $NTOKEN" "$N/api/v1/events" || true; } | head -1 | tr -d '
')"
  if [ "$SSE" = "event: connected" ]; then pass "via nginx: SSE arrives unbuffered"
  else fail "via nginx: SSE first line was '$SSE'"; fi
  if [ "${LONG_POLL:-0}" = "1" ]; then
    long_poll "via nginx: 60 s agent_recv long-poll" "$N" "$NTOKEN"
  fi
fi

exit "$FAILED"
