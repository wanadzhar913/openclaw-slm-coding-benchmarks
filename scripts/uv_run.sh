#!/usr/bin/env bash
# Run a command inside the uv-managed project environment.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec uv run --project "${ROOT}" "$@"