#!/usr/bin/env bash
# Run all llama.cpp benchmark configs and tear down services after each one.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIGS_DIR="${ROOT}/configs"
BENCHMARK="${ROOT}/src/run_openclaw_benchmark.py"
TEARDOWN_OPENCLAW="${ROOT}/scripts/teardown_openclaw_agent.sh"
LLAMA_CPP_CONTAINER="${LLAMA_CPP_CONTAINER_NAME:-llama-cpp-server}"

read_profile_name() {
  awk '/^name:[[:space:]]*/ { print $2; exit }' "$1"
}

teardown_all() {
  local profile="${1:-llamacpp}"
  echo
  echo "Tearing down services (profile: ${profile})..."
  if [[ -x "${TEARDOWN_OPENCLAW}" ]]; then
    bash "${TEARDOWN_OPENCLAW}" "${profile}" || true
  fi
  if docker container inspect "${LLAMA_CPP_CONTAINER}" >/dev/null 2>&1; then
    docker rm -f "${LLAMA_CPP_CONTAINER}" >/dev/null
    echo "Stopped llama.cpp container: ${LLAMA_CPP_CONTAINER}"
  fi
  echo "Teardown complete."
  echo
}

mapfile -t CONFIG_FILES < <(find "${CONFIGS_DIR}" -maxdepth 1 -type f -name 'llamacpp_*.yaml' | sort)
if ((${#CONFIG_FILES[@]} == 0)); then
  echo "No llama.cpp configs found in ${CONFIGS_DIR}" >&2
  exit 1
fi

echo "=================================================="
echo "========== Running all llama.cpp benchmarks ======"
echo "=================================================="
echo "Configs: ${#CONFIG_FILES[@]}"
echo

failures=()
for config in "${CONFIG_FILES[@]}"; do
  profile="$(read_profile_name "${config}")"
  if [[ -z "${profile}" ]]; then
    echo "Skipping ${config}: missing top-level name field" >&2
    failures+=("${config} (missing name)")
    continue
  fi

  echo "--------------------------------------------------"
  echo "Config:  ${config#"${ROOT}/"}"
  echo "Profile: ${profile}"
  echo "--------------------------------------------------"

  if uv run "${BENCHMARK}" --config "${config}"; then
    echo "Benchmark finished: ${config#"${ROOT}/"}"
  else
    echo "Benchmark failed: ${config#"${ROOT}/"}" >&2
    failures+=("${config#"${ROOT}/"}")
  fi

  teardown_all "${profile}"
done

echo "=================================================="
echo "========== Batch complete ========================"
echo "=================================================="
echo "Ran ${#CONFIG_FILES[@]} config(s)."

if ((${#failures[@]} > 0)); then
  echo "Failures (${#failures[@]}):" >&2
  for failed in "${failures[@]}"; do
    echo "  - ${failed}" >&2
  done
  exit 1
fi

echo "All benchmarks completed successfully."
