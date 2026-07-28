#!/usr/bin/env bash
# OpenClaw Docker gateway standby launcher (local | openai profile configs).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENCLAW_DIR="${ROOT}/openclaw"
BENCHMARK_VERIFY_PLUGIN_SOURCE="${ROOT}/plugins/benchmark-verify"
OPENCLAW_COMMIT="40d4e321105a860880657891e3a43920485dabc5"
OPENCLAW_REPO="https://github.com/openclaw/openclaw.git"
OPENCLAW_BENCHMARK_IMAGE="${OPENCLAW_BENCHMARK_IMAGE:-openclaw-benchmark:2026.6.9}"
OPENCLAW_IMAGE="${OPENCLAW_IMAGE:-${OPENCLAW_BENCHMARK_IMAGE}}"
OPENCLAW_GATEWAY_PORT="${OPENCLAW_GATEWAY_PORT:-18789}"
PROFILE="${1:-openai}"
CONFIG_ARG="${2:-}"
AGENT_MODE="${OPENCLAW_AGENT_MODE:-${3:-single}}"

resolve_config_source() {
  if [[ -n "${CONFIG_ARG}" ]]; then
    if [[ "${CONFIG_ARG}" = /* ]]; then
      CONFIG_SOURCE="${CONFIG_ARG}"
    else
      CONFIG_SOURCE="${ROOT}/${CONFIG_ARG#./}"
    fi
    return 0
  fi

  if [[ -f "${ROOT}/configs/${PROFILE}.yaml" ]]; then
    CONFIG_SOURCE="${ROOT}/configs/${PROFILE}.yaml"
    return 0
  fi

  if [[ "${PROFILE}" == "openai" && -f "${ROOT}/configs/openai_baseline.yaml" ]]; then
    CONFIG_SOURCE="${ROOT}/configs/openai_baseline.yaml"
    return 0
  fi

  echo "Usage: $0 <profile> [config.yaml|config.json]" >&2
  echo "Config not found for profile '${PROFILE}'." >&2
  echo "Expected ${ROOT}/configs/${PROFILE}.yaml or pass a config path as the second argument." >&2
  exit 1
}

resolve_config_source

if [[ ! -f "${CONFIG_SOURCE}" ]]; then
  echo "Config not found: ${CONFIG_SOURCE}" >&2
  exit 1
fi

export OPENCLAW_CONFIG_DIR="${ROOT}/.openclaw/${PROFILE}"
export OPENCLAW_WORKSPACE_DIR="${OPENCLAW_CONFIG_DIR}/workspace"
export OPENCLAW_AUTH_PROFILE_SECRET_DIR="${ROOT}/.openclaw-auth-profile-secrets/${PROFILE}"
export OPENCLAW_EXTRA_MOUNTS="${OPENCLAW_WORKSPACE_DIR}:/workspace:rw"
export OPENCLAW_DISABLE_BONJOUR="${OPENCLAW_DISABLE_BONJOUR:-1}"
export OPENCLAW_GATEWAY_BIND="${OPENCLAW_GATEWAY_BIND:-lan}"
OPENCLAW_GATEWAY_ENV="${ROOT}/configs/openclaw.gateway.env"

ensure_openclaw_image() {
  OPENCLAW_IMAGE="${OPENCLAW_IMAGE}" "${ROOT}/scripts/ensure_openclaw_image.sh"
}

ensure_openclaw_source() {
  if [[ ! -f "${OPENCLAW_DIR}/docker-compose.yml" ]]; then
    echo "Fetching OpenClaw source at ${OPENCLAW_COMMIT}..."
    rm -rf "${OPENCLAW_DIR}"
    mkdir -p "${OPENCLAW_DIR}"
    git init "${OPENCLAW_DIR}"
    git -C "${OPENCLAW_DIR}" remote add origin "${OPENCLAW_REPO}"
    git -C "${OPENCLAW_DIR}" fetch --depth 1 origin "${OPENCLAW_COMMIT}"
    git -C "${OPENCLAW_DIR}" checkout FETCH_HEAD
  fi
}

patch_docker_compose() {
  local compose="${OPENCLAW_DIR}/docker-compose.yml"
  if grep -q 'path: \.env' "${compose}"; then
    echo "Patching docker-compose.yml for Compose < v2.24..."
    perl -0pi -e 's/env_file:\n\s+- path: \.env\n\s+required: false/env_file:\n      - .env/g' "${compose}"
  fi
}

write_extra_compose() {
  local extra="${OPENCLAW_DIR}/docker-compose.extra.yml"
  cat >"${extra}" <<YAML
services:
  openclaw-gateway:
    volumes:
      - "${OPENCLAW_WORKSPACE_DIR}:/workspace:rw"
  openclaw-cli:
    volumes:
      - "${OPENCLAW_WORKSPACE_DIR}:/workspace:rw"
YAML
}

ensure_gateway_token() {
  if [[ -z "${OPENCLAW_GATEWAY_TOKEN:-}" && -f "${OPENCLAW_GATEWAY_ENV}" ]]; then
    # shellcheck disable=SC1090
    set -a
    source "${OPENCLAW_GATEWAY_ENV}"
    set +a
  fi
  OPENCLAW_GATEWAY_TOKEN="${OPENCLAW_GATEWAY_TOKEN:-local-dev-openclaw-token}"
  export OPENCLAW_GATEWAY_TOKEN
}

sync_profile_env() {
  mkdir -p "${OPENCLAW_CONFIG_DIR}"
  printf 'OPENCLAW_GATEWAY_TOKEN=%s\n' "${OPENCLAW_GATEWAY_TOKEN}" >"${OPENCLAW_CONFIG_DIR}/.env"
}

sync_compose_env() {
  local env_file="${OPENCLAW_DIR}/.env"
  local tmp
  tmp="$(mktemp)"
  if [[ -f "${env_file}" ]]; then
    grep -v -E '^(OPENCLAW_CONFIG_DIR|OPENCLAW_WORKSPACE_DIR|OPENCLAW_AUTH_PROFILE_SECRET_DIR|OPENCLAW_IMAGE|OPENCLAW_DISABLE_BONJOUR|OPENCLAW_GATEWAY_BIND|OPENCLAW_GATEWAY_TOKEN|OPENCLAW_EXTRA_MOUNTS|OPENAI_API_KEY)=' \
      "${env_file}" >"${tmp}" || true
  fi
  {
    cat "${tmp}" 2>/dev/null || true
    printf 'OPENCLAW_CONFIG_DIR=%s\n' "${OPENCLAW_CONFIG_DIR}"
    printf 'OPENCLAW_WORKSPACE_DIR=%s\n' "${OPENCLAW_WORKSPACE_DIR}"
    printf 'OPENCLAW_AUTH_PROFILE_SECRET_DIR=%s\n' "${OPENCLAW_AUTH_PROFILE_SECRET_DIR}"
    printf 'OPENCLAW_IMAGE=%s\n' "${OPENCLAW_IMAGE}"
    printf 'OPENCLAW_DISABLE_BONJOUR=%s\n' "${OPENCLAW_DISABLE_BONJOUR}"
    printf 'OPENCLAW_GATEWAY_BIND=%s\n' "${OPENCLAW_GATEWAY_BIND}"
    printf 'OPENCLAW_GATEWAY_TOKEN=%s\n' "${OPENCLAW_GATEWAY_TOKEN}"
    printf 'OPENCLAW_EXTRA_MOUNTS=%s\n' "${OPENCLAW_EXTRA_MOUNTS}"
    if [[ -f "${ROOT}/.env" ]] && grep -q '^OPENAI_API_KEY=' "${ROOT}/.env"; then
      grep '^OPENAI_API_KEY=' "${ROOT}/.env"
    fi
  } >"${env_file}"
  rm -f "${tmp}"
}

install_openclaw_config() {
  mkdir -p "${OPENCLAW_CONFIG_DIR}" "${OPENCLAW_WORKSPACE_DIR}" "${OPENCLAW_AUTH_PROFILE_SECRET_DIR}"
  local out
  out="$("${ROOT}/scripts/uv_run.sh" "${ROOT}/scripts/build_openclaw_config.py" \
    "${CONFIG_SOURCE}" \
    --state-dir "${OPENCLAW_CONFIG_DIR}" \
    --bind "${OPENCLAW_GATEWAY_BIND}" \
    --gateway-port "${OPENCLAW_GATEWAY_PORT}" \
    --gateway-token "${OPENCLAW_GATEWAY_TOKEN}" \
    --agent-mode "${AGENT_MODE}")"
  echo "Installed ${CONFIG_SOURCE} -> ${out} (agent_mode=${AGENT_MODE})"
}

sync_workspace_agent_files() {
  if [[ "${PROFILE}" == "openai" && "${AGENT_MODE}" == "single" ]]; then
    return 0
  fi

  if [[ "${AGENT_MODE}" == "multi" ]]; then
    sync_multi_agent_workspaces
    return 0
  fi

  local agents_src="${ROOT}/configs/AGENTS.md"
  local tools_src="${ROOT}/configs/TOOLS.md"
  for src in "${agents_src}" "${tools_src}"; do
    if [[ ! -f "${src}" ]]; then
      echo "Workspace agent file not found: ${src}" >&2
      exit 1
    fi
  done

  cp "${agents_src}" "${OPENCLAW_WORKSPACE_DIR}/AGENTS.md"
  cp "${tools_src}" "${OPENCLAW_WORKSPACE_DIR}/TOOLS.md"
  echo "Installed workspace agent files: ${OPENCLAW_WORKSPACE_DIR}/AGENTS.md, TOOLS.md"
}

sync_multi_agent_workspaces() {
  local tools_src="${ROOT}/configs/TOOLS.md"
  local role
  local agents_src
  local role_workspace
  local agent_dir

  if [[ ! -f "${tools_src}" ]]; then
    echo "Workspace agent file not found: ${tools_src}" >&2
    exit 1
  fi

  for role in coordinator planner coder verifier; do
    agents_src="${ROOT}/configs/AGENTS.${role}.md"
    if [[ ! -f "${agents_src}" ]]; then
      echo "Multi-agent role file not found: ${agents_src}" >&2
      exit 1
    fi
    role_workspace="${OPENCLAW_CONFIG_DIR}/workspace-${role}"
    agent_dir="${OPENCLAW_CONFIG_DIR}/agents/${role}/agent"
    mkdir -p "${role_workspace}" "${agent_dir}"
    cp "${agents_src}" "${role_workspace}/AGENTS.md"
    cp "${tools_src}" "${role_workspace}/TOOLS.md"
    echo "Installed ${role} persona workspace: ${role_workspace}/AGENTS.md"
  done
}

sync_openclaw_skills() {
  local src="${ROOT}/skills"
  local dest="${OPENCLAW_CONFIG_DIR}/skills"
  if [[ ! -d "${src}" ]]; then
    echo "Skills source not found: ${src}"
    exit 1
  fi
  mkdir -p "${dest}"
  if command -v rsync >/dev/null 2>&1; then
    rsync -a --delete "${src}/" "${dest}/"
  else
    cp -a "${src}/." "${dest}/"
  fi
  echo "Installed skills: ${src} -> ${dest}"
}

sync_benchmark_verify_plugin() {
  local dest="${OPENCLAW_WORKSPACE_DIR}/.benchmark-verify-plugin"
  if [[ ! -d "${BENCHMARK_VERIFY_PLUGIN_SOURCE}" ]]; then
    echo "Benchmark verify plugin source not found: ${BENCHMARK_VERIFY_PLUGIN_SOURCE}" >&2
    exit 1
  fi
  rm -rf "${dest}"
  mkdir -p "${dest}"
  cp -a "${BENCHMARK_VERIFY_PLUGIN_SOURCE}/." "${dest}/"
  echo "Installed benchmark verify plugin source: ${BENCHMARK_VERIFY_PLUGIN_SOURCE} -> ${dest}"
}

compose_args() {
  COMPOSE_ARGS=(-f docker-compose.yml -f docker-compose.extra.yml)
}

wait_for_gateway() {
  local url="$1"
  local label="$2"
  local attempts="${3:-60}"
  local delay="${4:-2}"
  local i=0
  while (( i < attempts )); do
    if curl -fsS "${url}" >/dev/null 2>&1; then
      echo "OpenClaw gateway ${label} (profile: ${PROFILE})"
      return 0
    fi
    sleep "${delay}"
    i=$((i + 1))
  done
  echo "OpenClaw gateway ${label} check timed out after $((attempts * delay))s" >&2
  echo "Recent gateway logs:" >&2
  docker compose "${COMPOSE_ARGS[@]}" logs --tail 40 openclaw-gateway >&2 || true
  return 1
}

echo "=================================================="
echo "========== Setting up OpenClaw agent... =========="
echo "=================================================="
echo

ensure_openclaw_source
ensure_openclaw_image
patch_docker_compose
write_extra_compose
ensure_gateway_token
sync_compose_env
install_openclaw_config
sync_workspace_agent_files
sync_profile_env
sync_openclaw_skills
sync_benchmark_verify_plugin
cd "${OPENCLAW_DIR}"
compose_args

export OPENCLAW_IMAGE
echo "Non-interactive standby startup (no onboarding, no dashboard prompts)"
if [[ "${OPENCLAW_IMAGE}" != "${OPENCLAW_BENCHMARK_IMAGE}" ]]; then
  echo "Pulling image: ${OPENCLAW_IMAGE}"
  docker compose "${COMPOSE_ARGS[@]}" pull openclaw-gateway openclaw-cli
fi

echo "Starting gateway (profile: ${PROFILE})..."
docker compose "${COMPOSE_ARGS[@]}" up -d --no-build --force-recreate openclaw-gateway

wait_for_gateway "http://127.0.0.1:18789/healthz" "is running" 60 2
wait_for_gateway "http://127.0.0.1:18789/readyz" "is ready" 60 2

# Install benchmark verify plugin into the running gateway container.
"${ROOT}/scripts/post_openclaw_install.sh"

echo "Restarting gateway to load installed plugins..."
docker compose "${COMPOSE_ARGS[@]}" restart openclaw-gateway
wait_for_gateway "http://127.0.0.1:18789/healthz" "is running" 60 2
wait_for_gateway "http://127.0.0.1:18789/readyz" "is ready" 60 2

dashboard_url="http://127.0.0.1:${OPENCLAW_GATEWAY_PORT}/#token=${OPENCLAW_GATEWAY_TOKEN}"
localhost_url="http://localhost:${OPENCLAW_GATEWAY_PORT}/#token=${OPENCLAW_GATEWAY_TOKEN}"

echo
echo "Gateway on standby:"
echo "  Profile:    ${PROFILE}"
echo "  Dashboard:  ${dashboard_url}"
echo "  Alt (WSL):  ${localhost_url}"
echo "  WebSocket:  ws://127.0.0.1:${OPENCLAW_GATEWAY_PORT}"
echo "  Config:     ${OPENCLAW_CONFIG_DIR}/openclaw.json"
echo "  Skills:     ${OPENCLAW_CONFIG_DIR}/skills"
echo "  Workspace:  ${OPENCLAW_WORKSPACE_DIR} -> /workspace"
echo "  Token:      ${OPENCLAW_GATEWAY_TOKEN}"
echo
echo "Login tips:"
echo "  - Copy/paste the full Dashboard URL (including #token=...). Terminal links drop the fragment."
echo "  - From Windows browser on WSL/Docker Desktop, try the Alt (WSL) localhost URL if 127.0.0.1 fails."
echo "  - Manual login: open http://127.0.0.1:${OPENCLAW_GATEWAY_PORT}/, set WebSocket to ws://127.0.0.1:${OPENCLAW_GATEWAY_PORT}, paste Token."
echo "  - If auth still fails, clear saved gateway settings in the browser and reconnect."
echo "  - Reprint URLs: bash scripts/print_openclaw_gateway_token.sh ${PROFILE}"
echo
echo "Docker note: device-auth bypass is enabled for local dev; token must match configs/openclaw.gateway.env"
echo
echo "=================================================="
echo "========== Starting benchmark tasks... ==========="
echo "=================================================="
echo
echo "Dispatch benchmark tasks separately, e.g.:"
echo "  uv run scripts/run_benchmark.py ${CONFIG_SOURCE} --profile ${PROFILE}"
