#!/bin/bash
# Stop hook: lint, type-check and test before Claude finishes a turn.
# Exit 2 sends the failure back to Claude so it fixes it; a second stop in a row is let through.
input=$(cat)
if printf '%s' "$input" | grep -q '"stop_hook_active": *true'; then
  exit 0
fi
cd "$CLAUDE_PROJECT_DIR" || exit 0
out=$( { uv run ruff check . && uv run mypy app && uv run pytest -q -x; } 2>&1 )
if [ $? -ne 0 ]; then
  printf 'Checks failed. Fix them before finishing:\n%s\n' "$(printf '%s' "$out" | tail -40)" >&2
  exit 2
fi
exit 0
