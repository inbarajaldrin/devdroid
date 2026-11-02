#!/usr/bin/env bash
# Print the current Claude Code session ID.
# Reliable under concurrency: each agent process carries its own
# CLAUDE_CODE_SESSION_ID, so this never confuses sibling sessions.
set -euo pipefail

if [[ -n "${CLAUDE_CODE_SESSION_ID:-}" ]]; then
  echo "$CLAUDE_CODE_SESSION_ID"
  exit 0
fi

echo "CLAUDE_CODE_SESSION_ID is not set; cannot determine session ID reliably." >&2
exit 1
