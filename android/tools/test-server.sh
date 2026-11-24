#!/usr/bin/env bash
# Seeded NotesMCP test server (a throwaway database, never the user's real data).
# Usage: tools/test-server.sh start [port] [--fresh]   (default port 8765, the one `phone.sh reverse` forwards)
#        tools/test-server.sh stop [port]
#        tools/test-server.sh creds [port]             -> prints BASE_URL and the test keys
# Key checks are ON even for the laptop itself, so adb reverse (which arrives as loopback) still tests real auth.
set -euo pipefail
PROBE="D:/dev/contract-probe"
sub="${1:-}"; [ $# -gt 0 ] && shift
port="${1:-8765}"
case "$sub" in
  start) shift || true; "$PROBE/start-test-server.sh" "$port" "$@" ;;
  stop)  "$PROBE/stop-test-server.sh" "$port" ;;
  creds) cat "$PROBE/data/$port/credentials.env" ;;
  *) echo "usage: test-server.sh <start|stop|creds> [port] [--fresh]" >&2; exit 1 ;;
esac
