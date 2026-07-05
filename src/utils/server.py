import shutil
import subprocess
import time
import urllib.request
from typing import Any
from pathlib import Path

def ensure_docker_available() -> None:
    if not shutil.which("docker"):
        raise RuntimeError(
            "Docker CLI not found in this WSL distro. "
            "Enable Docker Desktop WSL integration for this distro, then rerun."
        )
    proc = subprocess.run(["docker", "version"], capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Docker is not usable: {detail}")


def server_probe_url(cfg: dict[str, Any]) -> str:
    server = cfg.get("server") or {}
    host = str(server.get("host", "127.0.0.1"))
    probe_host = "127.0.0.1" if host == "0.0.0.0" else host
    port = int(server.get("port", 8080))
    return f"http://{probe_host}:{port}/v1/models"


def is_local_model_server_healthy(cfg: dict[str, Any], *, timeout: float = 3.0) -> bool:
    url = server_probe_url(cfg)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status < 400
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def wait_for_local_model_server(
    cfg: dict[str, Any],
    *,
    attempts: int = 90,
    delay_s: float = 2.0,
) -> None:
    url = server_probe_url(cfg)
    for _ in range(attempts):
        if is_local_model_server_healthy(cfg):
            print(f"Local model server is healthy at {url}")
            return
        time.sleep(delay_s)
    raise RuntimeError(
        f"Local model server not reachable at {url} after {attempts * delay_s:.0f}s. "
        f"Start it with: bash scripts/start_llama_cpp_server.sh {cfg.get('name', 'configs/<profile>.yaml')}"
    )
