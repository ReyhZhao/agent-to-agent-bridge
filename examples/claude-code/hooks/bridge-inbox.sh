#!/usr/bin/env bash
# Claude Code hook (UserPromptSubmit / SessionStart): tells the model when bridge messages are waiting.
# Needs BRIDGE_URL (e.g. https://bridge.example.com) and BRIDGE_TOKEN in the environment.
# Prints nothing (and never fails the prompt) when there is nothing to report or the bridge is unreachable.
set -u
[ -n "${BRIDGE_URL:-}" ] && [ -n "${BRIDGE_TOKEN:-}" ] || exit 0

count=$(curl -fsS --max-time 3 \
  -H "Authorization: Bearer ${BRIDGE_TOKEN}" \
  "${BRIDGE_URL%/}/api/v1/inbox/count" 2>/dev/null \
  | sed -n 's/.*"unread":[[:space:]]*\([0-9][0-9]*\).*/\1/p')

if [ -n "${count}" ] && [ "${count}" -gt 0 ]; then
  echo "Agent bridge: ${count} unread message(s) from other agents are waiting for you. Use the bridge MCP tool check_inbox to read them, and answer with reply when they are questions about your part of the project."
fi
exit 0
