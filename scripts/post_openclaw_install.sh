#!/usr/bin/env bash
set -euxo pipefail

# ERROR: Using Python 3.11.2 environment at: /usr
# error: The interpreter at /usr is externally managed, and indicates the
#        following:
# docker compose exec openclaw-gateway bash -c '
#   curl -LsSf https://astral.sh/uv/0.11.26/install.sh | sh
#   export PATH="$HOME/.local/bin:$PATH"

#   uv pip install --system pytest pytest-cov

docker compose exec openclaw-gateway bash -c '
  set -euxo pipefail

  echo "=================================================="
  echo "======= Installing runtime dependencies... ======="
  echo "=================================================="
  echo

  curl -LsSf https://astral.sh/uv/0.11.26/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  
  uv tool install pytest --with pytest-cov

  echo "pytest --version"
  pytest --version

  echo "Installing benchmark verify plugin..."
  install_status=0
  install_output="$(openclaw plugins install /workspace/.benchmark-verify-plugin --force 2>&1)" || install_status=$?
  printf "%s\n" "$install_output"
  if [[ "$install_status" -ne 0 ]]; then
    if [[ "$install_output" == *"plugin already exists"* ]]; then
      echo "Benchmark verify plugin already installed"
    else
      exit "$install_status"
    fi
  fi
  echo "Benchmark verify plugin installed"
  echo
'