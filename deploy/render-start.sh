#!/bin/sh
# Start NotesMCP on Render. On a fresh disk there is no API key and the server would refuse to
# listen publicly, so mint the first admin key once. The key goes to a file on the disk readable
# only by the service user, never to the service log (logs are kept and shared with the team).
set -eu

# Postgres (e.g. Supabase on the free plan): there is no disk or Shell to hand a key over on. The
# server refuses a public bind until a key exists, so on a database without one mint a read-only
# placeholder key and throw its secret away: nobody can use it, and it only lets the server start.
# Real keys are then created in Settings > API keys (sign in with NOTESMCP_MASTER_KEY from the
# service's Environment tab); revoke "render-bootstrap" there afterwards.
pg_has_key() {
  python - <<'PY'
import os
import sys

try:
    import psycopg
except ImportError:
    print("could not check for API keys: psycopg is not installed", file=sys.stderr)
    sys.exit(2)

try:
    with psycopg.connect(os.environ["NOTESMCP_DATABASE_URL"], connect_timeout=15) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM notesmcp.api_keys WHERE revoked_at IS NULL"
        ).fetchone()[0]
except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
    count = 0
except Exception as exc:  # any other failure: start without minting, the server explains
    print(f"could not check for API keys: {type(exc).__name__}", file=sys.stderr)
    sys.exit(2)
sys.exit(0 if count else 1)
PY
}

case "${NOTESMCP_DATABASE_URL:-}" in
  postgres://*|postgresql://*)
    rc=0
    pg_has_key || rc=$?
    if [ "$rc" -eq 1 ]; then
      notesmcp --mint-key render-bootstrap --scope read --kind person > /dev/null
      echo "No API key yet: minted a read-only placeholder key (secret discarded)."
      echo "Create keys in Settings > API keys, then revoke render-bootstrap."
    fi
    exec notesmcp --web
    ;;
esac

DB="${NOTESMCP_SQLITE_PATH:-/data/notes.db}"
KEY_FILE="${NOTESMCP_FIRST_KEY_FILE:-$(dirname "$DB")/FIRST_ADMIN_KEY}"
mkdir -p "$(dirname "$DB")" "$(dirname "$KEY_FILE")"

has_key() {
  python - "$DB" <<'PY'
import os
import sqlite3
import sys

path = sys.argv[1]
if not os.path.exists(path):
    sys.exit(1)
try:
    count = sqlite3.connect(path).execute(
        "SELECT COUNT(*) FROM api_keys WHERE revoked_at IS NULL"
    ).fetchone()[0]
except sqlite3.Error:
    count = 0
sys.exit(0 if count else 1)
PY
}

if ! has_key; then
  (
    umask 077
    notesmcp --mint-key render-admin --scope admin --kind person > "$KEY_FILE"
  )
  chmod 600 "$KEY_FILE"
  if ! grep -q '^nmcp_' "$KEY_FILE"; then
    echo "Could not create the first admin key; see the lines above." >&2
    rm -f "$KEY_FILE"
    exit 1
  fi
  echo "No API key yet: created the first admin key and wrote it to $KEY_FILE (mode 600)."
  echo "Read it from the service Shell with: cat $KEY_FILE"
  echo "Then delete the file: rm $KEY_FILE"
fi

exec notesmcp --web
