#!/usr/bin/env bash
# Download Qwen3.5-0.8B GGUF quantizations for benchmarking.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODELS_DIR="${ROOT}/models"
mkdir -p "$MODELS_DIR"

QUANT="${1:-all}"
REPO="unsloth/Qwen3.5-0.8B-GGUF"

download_one() {
  local file="$1"
  echo "Downloading ${file}..."
  "${ROOT}/scripts/uv_run.sh" python3 - <<PY
from huggingface_hub import hf_hub_download
import shutil, os
dest = hf_hub_download(repo_id="${REPO}", filename="${file}", local_dir="${MODELS_DIR}")
print(f"Saved: {dest}")
PY
}

case "$QUANT" in
  q8)
    download_one "Qwen3.5-0.8B-Q8_0.gguf"
    ;;
  q5)
    download_one "Qwen3.5-0.8B-Q5_K_M.gguf"
    ;;
  q4)
    download_one "Qwen3.5-0.8B-Q4_K_M.gguf"
    ;;
  all)
    download_one "Qwen3.5-0.8B-Q8_0.gguf"
    download_one "Qwen3.5-0.8B-Q5_K_M.gguf"
    download_one "Qwen3.5-0.8B-Q4_K_M.gguf"
    ;;
  *)
    echo "Usage: $0 [q8|q5|q4|all]"
    exit 1
    ;;
esac

echo "Models ready in ${MODELS_DIR}"
