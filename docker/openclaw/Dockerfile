# Extend the published OpenClaw image with benchmark Python tooling.
# Build: docker build -t openclaw-benchmark:2026.6.9 -f docker/openclaw/Dockerfile .
# Use:   OPENCLAW_IMAGE=openclaw-benchmark:2026.6.9 bash scripts/setup_openclaw_agent.sh openai

ARG OPENCLAW_BASE_IMAGE=alpine/openclaw:2026.6.9
FROM ${OPENCLAW_BASE_IMAGE}

USER root

RUN apt-get update \
  && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    python3-pip \
  && python3 -m pip install --no-cache-dir --break-system-packages --upgrade \
    pip \
    pytest \
    pytest-cov \
    pandas \
    openpyxl \
    uv \
  && apt-get clean \
  && rm -rf /var/lib/apt/lists/*

USER node
