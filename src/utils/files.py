import yaml
from typing import Any
from pathlib import Path

def load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Config root must be an object: {path}")
    return data


def is_openai_profile(cfg: dict[str, Any]) -> bool:
    return (cfg.get("model") or {}).get("provider") == "openai"


def resolve_profile(cfg: dict[str, Any]) -> str:
    if is_openai_profile(cfg):
        return "openai"
    name = str(cfg.get("name") or "")
    if not name:
        raise ValueError("Local config is missing required field: name")
    return name