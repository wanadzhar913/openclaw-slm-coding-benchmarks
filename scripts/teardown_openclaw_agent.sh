#!/usr/bin/env bash
# Teardown OpenClaw Docker gateway stack started by setup_openclaw_agent.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENCLAW_DIR="${ROOT}/openclaw"
PROFILE="${1:-openai}"

if [[ ! -f "${OPENCLAW_DIR}/docker-compose.yml" ]]; then
  echo "OpenClaw compose files not found at ${OPENCLAW_DIR}; nothing to tear down."
  exit 0
fi

COMPOSE_ARGS=(-f docker-compose.yml)
if [[ -f "${OPENCLAW_DIR}/docker-compose.extra.yml" ]]; then
  COMPOSE_ARGS+=(-f docker-compose.extra.yml)
fi

cd "${OPENCLAW_DIR}"
echo "Stopping OpenClaw Docker stack (profile: ${PROFILE})..."
docker compose "${COMPOSE_ARGS[@]}" down --remove-orphans
echo "OpenClaw gateway stopped."
