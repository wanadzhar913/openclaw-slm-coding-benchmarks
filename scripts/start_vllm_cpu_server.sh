#!/usr/bin/env bash
# Start vLLM CPU OpenAI-compatible server (Docker) for OpenClaw integration.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="${1:-${ROOT}/configs/vllm_baseline.yaml}"

VLLM_IMAGE="${VLLM_IMAGE:-vllm/vllm-openai-cpu:v0.24.0}"
VLLM_SOURCE_DIR="${VLLM_SOURCE_DIR:-${ROOT}/vllm_source}"
VLLM_REPO="${VLLM_REPO:-https://github.com/vllm-project/vllm.git}"
VLLM_TAG="${VLLM_TAG:-v0.8.4}"
VLLM_BUILD_IMAGE="${VLLM_BUILD_IMAGE:-0}"
VLLM_CONTAINER_NAME="${VLLM_CONTAINER_NAME:-vllm-cpu-server}"
VLLM_SHM_SIZE="${VLLM_SHM_SIZE:-4g}"
HF_CACHE_DIR="${HF_CACHE_DIR:-${HOME}/.cache/huggingface}"

DEFAULT_MODEL_ID="Qwen/Qwen3.5-0.8B"
DEFAULT_SERVED_MODEL_NAME="qwen3.5-0.8b"
DEFAULT_DTYPE="bfloat16"
DEFAULT_MAX_MODEL_LEN=8192
DEFAULT_TENSOR_PARALLEL=1
DEFAULT_VLLM_CPU_KVCACHE_SPACE=10
DEFAULT_VLLM_CPU_OMP_THREADS_BIND="0,2,4,6"
DEFAULT_VLLM_CPU_MOE_PREPACK=1
DEFAULT_SERVER_HOST="0.0.0.0"
DEFAULT_SERVER_PORT=8000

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

detect_default_omp_bind() {
  local n="${1:-4}"
  local cpu_count
  cpu_count="$(nproc 2>/dev/null || echo "${n}")"
  if (( cpu_count < 1 )); then
    cpu_count=1
  fi
  if (( n > cpu_count )); then
    n="${cpu_count}"
  fi
  if (( n < 1 )); then
    n=1
  fi
  echo "0-$((n - 1))"
}

ensure_vllm_source() {
  if [[ -f "${VLLM_SOURCE_DIR}/docker/Dockerfile.cpu" ]]; then
    return 0
  fi

  echo "Fetching vLLM source at ${VLLM_TAG}..."
  rm -rf "${VLLM_SOURCE_DIR}"
  git clone --depth 1 --branch "${VLLM_TAG}" "${VLLM_REPO}" "${VLLM_SOURCE_DIR}"
}

build_vllm_image() {
  ensure_vllm_source
  echo "Building vLLM CPU image: ${VLLM_IMAGE}"
  docker build \
    -f docker/Dockerfile.cpu \
    --tag "${VLLM_IMAGE}" \
    --target vllm-openai \
    "${VLLM_SOURCE_DIR}"
}

ensure_vllm_image() {
  if docker image inspect "${VLLM_IMAGE}" >/dev/null 2>&1; then
    return 0
  fi

  if [[ "${VLLM_BUILD_IMAGE}" == "1" ]]; then
    build_vllm_image
    return 0
  fi

  echo "Pulling vLLM CPU image: ${VLLM_IMAGE}"
  docker pull "${VLLM_IMAGE}"
}

if [[ ! -f "${CONFIG}" ]]; then
  echo "Config not found: ${CONFIG}" >&2
  exit 1
fi

model_id="$(read_yaml_value "${CONFIG}" model id "${DEFAULT_MODEL_ID}")"
served_model_name="$(read_yaml_value "${CONFIG}" model served_model_name "${DEFAULT_SERVED_MODEL_NAME}")"
dtype="$(read_yaml_value "${CONFIG}" model dtype "${DEFAULT_DTYPE}")"
max_model_len="$(read_yaml_value "${CONFIG}" model max_model_len "${DEFAULT_MAX_MODEL_LEN}")"
max_num_batched_tokens="$(read_yaml_value "${CONFIG}" model max_num_batched_tokens "")"
max_num_seqs="$(read_yaml_value "${CONFIG}" model max_num_seqs "")"
enforce_eager="$(read_yaml_value "${CONFIG}" model enforce_eager "false")"
tensor_parallel="$(read_yaml_value "${CONFIG}" model tensor_parallel "${DEFAULT_TENSOR_PARALLEL}")"
quantization="$(read_yaml_value "${CONFIG}" model quantization "")"
kv_cache_space="$(read_yaml_value "${CONFIG}" cpu VLLM_CPU_KVCACHE_SPACE "${DEFAULT_VLLM_CPU_KVCACHE_SPACE}")"
omp_threads_bind="$(read_yaml_value "${CONFIG}" cpu VLLM_CPU_OMP_THREADS_BIND "${DEFAULT_VLLM_CPU_OMP_THREADS_BIND}")"
moe_prepack="$(read_yaml_value "${CONFIG}" cpu VLLM_CPU_MOE_PREPACK "${DEFAULT_VLLM_CPU_MOE_PREPACK}")"
server_host="$(read_yaml_value "${CONFIG}" server host "${DEFAULT_SERVER_HOST}")"
server_port="$(read_yaml_value "${CONFIG}" server port "${DEFAULT_SERVER_PORT}")"

if [[ -z "${omp_threads_bind}" ]]; then
  omp_threads_bind="$(detect_default_omp_bind 6)"
fi

ensure_vllm_image

mkdir -p "${HF_CACHE_DIR}"

docker_args=(
  run
  --rm
  --name "${VLLM_CONTAINER_NAME}"
  --privileged=true
  --shm-size="${VLLM_SHM_SIZE}"
  -p "${server_port}:8000"
  -e "VLLM_CPU_KVCACHE_SPACE=${kv_cache_space}"
  -e "VLLM_CPU_OMP_THREADS_BIND=${omp_threads_bind}"
  -e "VLLM_CPU_MOE_PREPACK=${moe_prepack}"
  -v "${HF_CACHE_DIR}:/root/.cache/huggingface"
)

if [[ -n "${HF_TOKEN:-}" ]]; then
  docker_args+=(-e "HF_TOKEN=${HF_TOKEN}")
fi

if docker container inspect "${VLLM_CONTAINER_NAME}" >/dev/null 2>&1; then
  echo "Stopping existing container: ${VLLM_CONTAINER_NAME}"
  docker rm -f "${VLLM_CONTAINER_NAME}" >/dev/null
fi

server_args=(
  --model="${model_id}"
  --served-model-name="${served_model_name}"
  --dtype="${dtype}"
  --max-model-len="${max_model_len}"
  --host="0.0.0.0"
  --port="8000"
)

if [[ "${tensor_parallel}" != "1" ]]; then
  server_args+=(--tensor-parallel-size "${tensor_parallel}" --distributed-executor-backend mp)
fi

if [[ -n "${quantization}" ]]; then
  server_args+=(--quantization "${quantization}")
fi

if [[ -n "${max_num_batched_tokens}" ]]; then
  server_args+=(--max-num-batched-tokens "${max_num_batched_tokens}")
fi

if [[ -n "${max_num_seqs}" ]]; then
  server_args+=(--max-num-seqs "${max_num_seqs}")
fi

if [[ "${enforce_eager,,}" == "true" ]]; then
  server_args+=(--enforce-eager)
fi

echo "=================================================="
echo "========== Starting vLLM CPU server... =========="
echo "=================================================="
echo
echo "Starting vLLM CPU server in Docker"
echo "  Image:                 ${VLLM_IMAGE}"
echo "  Config:                ${CONFIG}"
echo "  Model:                 ${model_id}"
echo "  Served model name:     ${served_model_name}"
echo "  Listen:                ${server_host}:${server_port} (container: 0.0.0.0:8000)"
echo "  dtype:                 ${dtype}"
echo "  max_model_len:         ${max_model_len}"
if [[ -n "${max_num_batched_tokens}" ]]; then
  echo "  max_num_batched_tokens: ${max_num_batched_tokens}"
fi
if [[ -n "${max_num_seqs}" ]]; then
  echo "  max_num_seqs:          ${max_num_seqs}"
fi
echo "  tensor_parallel:       ${tensor_parallel}"
if [[ -n "${quantization}" ]]; then
  echo "  quantization:          ${quantization}"
fi
if [[ "${enforce_eager,,}" == "true" ]]; then
  echo "  enforce_eager:         true"
fi
echo "  VLLM_CPU_KVCACHE_SPACE: ${kv_cache_space} GiB"
echo "  VLLM_CPU_OMP_THREADS_BIND: ${omp_threads_bind}"
echo "  VLLM_CPU_MOE_PREPACK:  ${moe_prepack}"
echo "  HF cache:              ${HF_CACHE_DIR}"
echo
echo "docker ${docker_args[*]} ${VLLM_IMAGE} ${server_args[*]}"
echo
exec docker "${docker_args[@]}" "${VLLM_IMAGE}" "${server_args[@]}"
echo
