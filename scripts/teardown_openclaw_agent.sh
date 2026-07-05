#!/usr/bin/env bash
# Teardown OpenClaw Docker gateway stack started by setup_openclaw_agent.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENCLAW_DIR="${ROOT}/openclaw"
PROFILE="${1:-openai}"

compose_args() {
  COMPOSE_ARGS=(-f docker-compose.yml)
  if [[ -f "${OPENCLAW_DIR}/docker-compose.extra.yml" ]]; then
    COMPOSE_ARGS+=(-f docker-compose.extra.yml)
  fi
}

teardown_with_compose() {
  compose_args
  cd "${OPENCLAW_DIR}"
  echo "Stopping OpenClaw Docker stack (profile: ${PROFILE})..."
  docker compose "${COMPOSE_ARGS[@]}" down --remove-orphans
}

teardown_containers_directly() {
  local containers=()
  while IFS= read -r name; do
    [[ -n "${name}" ]] && containers+=("${name}")
  done < <(docker ps -aq --filter "name=openclaw-" 2>/dev/null || true)

  if ((${#containers[@]} == 0)); then
    echo "No OpenClaw containers found to stop."
    return 0
  fi

  echo "OpenClaw compose files not found at ${OPENCLAW_DIR}."
  echo "Stopping OpenClaw containers directly (profile: ${PROFILE})..."
  docker stop "${containers[@]}"
  docker rm "${containers[@]}"
}

if [[ -f "${OPENCLAW_DIR}/docker-compose.yml" ]]; then
  teardown_with_compose
else
  teardown_containers_directly
fi

echo "OpenClaw gateway stopped."
