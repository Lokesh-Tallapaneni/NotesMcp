#!/usr/bin/env bash
# Lint Python files after Edit/Write/MultiEdit.
# Exit 2 + stderr makes Claude Code surface the failure back to the model so it self-corrects.
# Skips non-Python files and files outside the project tree.

set -u

input="$(cat)"
tool_name="$(printf '%s' "$input" | jq -r '.tool_name // empty')"

case "$tool_name" in
  Edit|Write|MultiEdit) ;;
  *) exit 0 ;;
esac

# Collect file paths. MultiEdit groups edits under tool_input.edits[].file_path; Edit/Write use tool_input.file_path.
mapfile -t paths < <(
  printf '%s' "$input" | jq -r '
    .tool_input as $ti
    | ([$ti.file_path] + ($ti.edits // [] | map(.file_path)))
    | map(select(. != null and . != ""))
    | unique[]
  ' | tr -d '\r'
)

[ "${#paths[@]}" -eq 0 ] && exit 0

py_paths=()
for p in "${paths[@]}"; do
  case "$p" in
    *.py|*.pyi) py_paths+=("$p") ;;
  esac
done

[ "${#py_paths[@]}" -eq 0 ] && exit 0

# Resolve project root from this script's location (.claude/hooks/ -> repo root)
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root" || { echo "ruff-check hook: cannot cd to repo root" >&2; exit 2; }

if ! command -v ruff >/dev/null 2>&1; then
  echo "ruff-check hook: 'ruff' not on PATH; skipping" >&2
  exit 0
fi

# Only lint files under the project tree
in_tree=()
for p in "${py_paths[@]}"; do
  case "$p" in
    "$repo_root"*) in_tree+=("$p") ;;
  esac
done

[ "${#in_tree[@]}" -eq 0 ] && exit 0

if ! out="$(ruff check --no-fix --force-exclude --output-format=concise "${in_tree[@]}" 2>&1)"; then
  {
    echo "ruff check failed for:"
    for p in "${in_tree[@]}"; do echo "  - $p"; done
    echo
    echo "$out"
    echo
    echo "Fix the lint errors above before continuing. Run: ruff check --fix <file>"
  } >&2
  exit 2
fi

exit 0
