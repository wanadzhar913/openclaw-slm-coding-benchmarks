#!/usr/bin/env bash
# Build a custom OpenClaw image with pytest, pytest-cov, pandas, uv, and pip.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENCLAW_BASE_IMAGE="${OPENCLAW_BASE_IMAGE:-alpine/openclaw:2026.6.9}"
OPENCLAW_BENCHMARK_IMAGE="${OPENCLAW_BENCHMARK_IMAGE:-openclaw-benchmark:2026.6.9}"
OPENCLAW_IMAGE="${OPENCLAW_IMAGE:-${OPENCLAW_BENCHMARK_IMAGE}}"

if docker image inspect "${OPENCLAW_IMAGE}" >/dev/null 2>&1; then
  echo "Image already present: ${OPENCLAW_IMAGE}"
  exit 0
fi

echo "Building ${OPENCLAW_IMAGE} from ${OPENCLAW_BASE_IMAGE}..."

docker build \
  --build-arg "OPENCLAW_BASE_IMAGE=${OPENCLAW_BASE_IMAGE}" \
  -t "${OPENCLAW_IMAGE}" \
  -f "${ROOT}/docker/openclaw/Dockerfile" \
  "${ROOT}"

echo "Built ${OPENCLAW_IMAGE}"
