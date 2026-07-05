#!/usr/bin/env bash
# Print the gateway token and dashboard URL for an OpenClaw profile.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE="${1:-openai}"
OPENCLAW_GATEWAY_PORT="${OPENCLAW_GATEWAY_PORT:-18789}"
OPENCLAW_GATEWAY_ENV="${ROOT}/configs/openclaw.gateway.env"

if [[ -f "${OPENCLAW_GATEWAY_ENV}" ]]; then
  # shellcheck disable=SC1090
  set -a
  source "${OPENCLAW_GATEWAY_ENV}"
  set +a
fi

if [[ -z "${OPENCLAW_GATEWAY_TOKEN:-}" ]]; then
  echo "No gateway token found in ${OPENCLAW_GATEWAY_ENV}" >&2
  exit 1
fi

dashboard_url="http://127.0.0.1:${OPENCLAW_GATEWAY_PORT}/#token=${OPENCLAW_GATEWAY_TOKEN}"
localhost_url="http://localhost:${OPENCLAW_GATEWAY_PORT}/#token=${OPENCLAW_GATEWAY_TOKEN}"

echo "Profile:      ${PROFILE}"
echo "Dashboard:    ${dashboard_url}"
echo "Alt (WSL):    ${localhost_url}"
echo "WebSocket:    ws://127.0.0.1:${OPENCLAW_GATEWAY_PORT}"
echo "Token:        ${OPENCLAW_GATEWAY_TOKEN}"
echo
echo "Copy the full Dashboard URL (including #token=...). Terminal links often drop the fragment."
echo "If auto-login fails, open http://127.0.0.1:${OPENCLAW_GATEWAY_PORT}/ and paste the token above."
echo "Gateway URL field expects ws://127.0.0.1:${OPENCLAW_GATEWAY_PORT}, not the http dashboard URL."
