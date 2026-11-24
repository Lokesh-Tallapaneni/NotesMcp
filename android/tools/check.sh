#!/usr/bin/env bash
# The quality gate: format, static analysis, unit and architecture tests, and a debug build.
# Usage: tools/check.sh [--fast]   (--fast skips the debug build)
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=env.sh
source tools/env.sh

tasks=(ktlintCheck detekt testDebugUnitTest)
if [ "${1:-}" != "--fast" ]; then tasks+=(assembleDebug); fi

./gradlew "${tasks[@]}" --console=plain
python tools/test_pick_button.py >/dev/null && echo "tools tests: ok"
echo "check: ok"
