#!/usr/bin/env bash
# Ensure OPENCLAW_IMAGE exists locally (build benchmark image or pull remote).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENCLAW_BENCHMARK_IMAGE="${OPENCLAW_BENCHMARK_IMAGE:-openclaw-benchmark:2026.6.9}"
OPENCLAW_IMAGE="${OPENCLAW_IMAGE:-${OPENCLAW_BENCHMARK_IMAGE}}"

if docker image inspect "${OPENCLAW_IMAGE}" >/dev/null 2>&1; then
  echo "Using local image: ${OPENCLAW_IMAGE}"
  exit 0
fi

echo "Image not found locally: ${OPENCLAW_IMAGE}"

if [[ "${OPENCLAW_IMAGE}" == "${OPENCLAW_BENCHMARK_IMAGE}" ]]; then
  OPENCLAW_IMAGE="${OPENCLAW_IMAGE}" "${ROOT}/scripts/build_openclaw_image.sh"
  exit 0
fi

echo "Pulling remote image: ${OPENCLAW_IMAGE}"
docker pull "${OPENCLAW_IMAGE}"
