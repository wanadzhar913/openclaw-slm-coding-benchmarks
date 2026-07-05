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

  curl -LsSf https://astral.sh/uv/0.11.26/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  
  uv tool install pytest --with pytest-cov

  pytest --version

  echo "Installing diffs plugin..."
  openclaw plugins install diffs
  echo "Diffs plugin installed"
'