#!/usr/bin/env bash
# Start llama.cpp OpenAI-compatible server (Docker) for OpenClaw integration.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="${1:-${ROOT}/configs/baseline.yaml}"

LLAMA_CPP_IMAGE="${LLAMA_CPP_IMAGE:-ghcr.io/ggml-org/llama.cpp:server-b9859}"
MODEL_ALIAS="${MODEL_ALIAS:-qwen3.5-0.8b}"
CONTAINER_NAME="${LLAMA_CPP_CONTAINER_NAME:-llama-cpp-server}"

DEFAULT_MODEL_PATH="models/Qwen3.5-0.8B-Q8_0.gguf"
DEFAULT_N_CTX=8192
DEFAULT_N_THREADS=4
DEFAULT_N_BATCH=512
DEFAULT_USE_MMAP=true
DEFAULT_USE_MLOCK=false
DEFAULT_SERVER_HOST="0.0.0.0"
DEFAULT_SERVER_PORT=8080
DEFAULT_GPU_LAYERS=0
KV_CACHE_TYPE_UNSET="__UNSET__"

read_yaml_value() {
  local file="$1"
  local section="$2"
  local key="$3"
  local default="${4:-}"

  awk -v section="${section}" -v key="${key}" -v default_val="${default}" '
    BEGIN { in_section = 0; found = 0 }
    $0 ~ "^" section ":[[:space:]]*$" { in_section = 1; next }
    in_section && /^[^[:space:]#]/ { in_section = 0 }
    in_section && $1 == key ":" {
      sub(/^[^:]*:[[:space:]]*/, "")
      gsub(/^["'\'']|["'\'']$/, "")
      print
      found = 1
      exit
    }
    END {
      if (!found && default_val != "") {
        print default_val
      }
    }
  ' "${file}"
}

to_bool_flag() {
  local value="$1"
  case "${value,,}" in
    true|1|yes|on) echo "true" ;;
    *) echo "false" ;;
  esac
}

if [[ ! -f "${CONFIG}" ]]; then
  echo "Config not found: ${CONFIG}" >&2
  exit 1
fi

model_path_rel="$(read_yaml_value "${CONFIG}" model path "${DEFAULT_MODEL_PATH}")"
n_ctx="$(read_yaml_value "${CONFIG}" model n_ctx "${DEFAULT_N_CTX}")"
n_threads="$(read_yaml_value "${CONFIG}" model n_threads "${DEFAULT_N_THREADS}")"
n_batch="$(read_yaml_value "${CONFIG}" model n_batch "${DEFAULT_N_BATCH}")"
use_mmap="$(read_yaml_value "${CONFIG}" model use_mmap "${DEFAULT_USE_MMAP}")"
use_mlock="$(read_yaml_value "${CONFIG}" model use_mlock "${DEFAULT_USE_MLOCK}")"
server_host="$(read_yaml_value "${CONFIG}" server host "${DEFAULT_SERVER_HOST}")"
server_port="$(read_yaml_value "${CONFIG}" server port "${DEFAULT_SERVER_PORT}")"
gpu_layers="$(read_yaml_value "${CONFIG}" model gpu_layers "${DEFAULT_GPU_LAYERS}")"
kv_cache_type="$(read_yaml_value "${CONFIG}" model kv_cache_type "${KV_CACHE_TYPE_UNSET}")"
model_path_host="${ROOT}/${model_path_rel}"
if [[ ! -f "${model_path_host}" ]]; then
  echo "Missing model file: ${model_path_host}" >&2
  echo "Download it with: bash scripts/download_models.sh q4" >&2
  exit 1
fi

models_dir="${ROOT}/models"
model_filename="${model_path_rel#models/}"
container_model_path="/models/${model_filename}"

# Inside Docker we always bind on all interfaces; host/port mapping is handled
# by docker -p.
container_host="0.0.0.0"

docker_args=(
  run
  --rm
  --name "${CONTAINER_NAME}"
  -v "${models_dir}:/models:ro"
  -p "${server_port}:${server_port}"
)

if [[ "${kv_cache_type}" != "${KV_CACHE_TYPE_UNSET}" \
  && -n "${kv_cache_type}" \
  && "${kv_cache_type}" != "null" ]]; then
  docker_args+=(
    -e "LLAMA_ARG_CACHE_TYPE_K=${kv_cache_type}"
    -e "LLAMA_ARG_CACHE_TYPE_V=${kv_cache_type}"
  )
fi

if docker container inspect "${CONTAINER_NAME}" >/dev/null 2>&1; then
  echo "Stopping existing container: ${CONTAINER_NAME}"
  docker rm -f "${CONTAINER_NAME}" >/dev/null
fi

server_args=(
  -m "${container_model_path}"
  -a "${MODEL_ALIAS}"
  -c "${n_ctx}"
  -t "${n_threads}"
  -ub "${n_batch}"
  --host "${container_host}"
  --port "${server_port}"
  --gpu-layers "${gpu_layers}"
)

if [[ "$(to_bool_flag "${use_mmap}")" == "false" ]]; then
  server_args+=(--no-mmap)
fi

if [[ "$(to_bool_flag "${use_mlock}")" == "true" ]]; then
  server_args+=(--mlock)
fi

echo "=================================================="
echo "========== Starting llama.cpp server... =========="
echo "=================================================="
echo
echo "Starting llama.cpp server in Docker"
echo "  Image:      ${LLAMA_CPP_IMAGE}"
echo "  Config:     ${CONFIG}"
echo "  Model:      ${model_path_host}"
echo "  Alias:      ${MODEL_ALIAS}"
echo "  Listen:     ${server_host}:${server_port} (container: ${container_host}:${server_port})"
echo "  n_ctx:      ${n_ctx}"
echo "  n_threads:  ${n_threads}"
echo "  n_batch:    ${n_batch} (-ub)"
echo "  use_mmap:   ${use_mmap}"
echo "  use_mlock:  ${use_mlock}"
echo "  gpu_layers: ${gpu_layers}"
if [[ "${kv_cache_type}" != "${KV_CACHE_TYPE_UNSET}" \
  && -n "${kv_cache_type}" \
  && "${kv_cache_type}" != "null" ]]; then
  echo "  kv_cache_type: ${kv_cache_type} (K and V)"
fi
echo
echo "docker ${docker_args[*]} ${LLAMA_CPP_IMAGE} ${server_args[*]}"
echo

exec docker "${docker_args[@]}" "${LLAMA_CPP_IMAGE}" "${server_args[@]}"
echo
