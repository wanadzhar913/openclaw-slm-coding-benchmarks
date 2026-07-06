#!/usr/bin/env bash
set -euo pipefail

docker compose exec openclaw-gateway bash -c '
  set -euo pipefail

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
