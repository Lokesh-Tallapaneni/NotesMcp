#!/bin/sh
# Start NotesMCP on Render. On a fresh disk there is no API key and the server would refuse to
# listen publicly, so mint the first admin key once (it is printed once, in the service log).
set -eu

DB="${NOTESMCP_SQLITE_PATH:-/data/notes.db}"
mkdir -p "$(dirname "$DB")"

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
  echo "No API key yet: creating the first admin key. Copy it from this log now; it is shown once."
  notesmcp --mint-key render-admin --scope admin --kind person
fi

exec notesmcp --web
