#!/usr/bin/env python3
"""Build OpenClaw gateway JSON from benchmark YAML/JSON configs."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
GATEWAY_ENV_FILE = ROOT / "configs" / "openclaw.gateway.env"
DEFAULT_GATEWAY_TOKEN = "local-dev-openclaw-token"
DEFAULT_LOCAL_CONTEXT_TOKENS = 131_072
DEFAULT_LOCAL_MAX_TOKENS = 4096
MAX_AGENT_TIMEOUT_SECONDS = 300
MULTI_AGENT_IDS = ("coordinator", "planner", "coder", "verifier")
CONTAINER_STATE_ROOT = "/home/node/.openclaw"
VALID_AGENT_MODES = frozenset({"single", "multi"})
BENCHMARK_HARNESS_META_FILE = "benchmark-harness.json"

OPENAI_MODELS: dict[str, dict[str, Any]] = {
    "gpt-4o-mini": {
        "id": "gpt-4o-mini",
        "name": "GPT-4o mini",
        "contextWindow": 128_000,
        "maxTokens": 16_384,
    },
    "gpt-4o": {
        "id": "gpt-4o",
        "name": "GPT-4o",
        "contextWindow": 128_000,
        "maxTokens": 16_384,
    },
}


def default_gateway_token() -> str:
    if not GATEWAY_ENV_FILE.is_file():
        return DEFAULT_GATEWAY_TOKEN
    for line in GATEWAY_ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("OPENCLAW_GATEWAY_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return DEFAULT_GATEWAY_TOKEN


def resolve_model_ref(cfg: dict[str, Any]) -> str:
    openclaw_cfg = cfg.get("openclaw") or {}
    if model := openclaw_cfg.get("model"):
        return str(model)

    model_cfg = cfg.get("model") or {}
    if model_cfg.get("provider") == "openai":
        return f"openai-chat/{model_cfg['id']}"

    return "local/qwen3.5-0.8b"


def discover_project_skills(skills_dir: Path = SKILLS_DIR) -> list[str]:
    if not skills_dir.is_dir():
        return []
    return sorted(
        {path.parent.name for path in skills_dir.rglob("SKILL.md") if path.is_file()}
    )


def apply_project_skills(config: dict[str, Any]) -> dict[str, Any]:
    names = discover_project_skills()
    if not names:
        return config

    agents = config.setdefault("agents", {})
    defaults = agents.setdefault("defaults", {})
    defaults["skills"] = names

    skills = config.setdefault("skills", {})
    entries = skills.setdefault("entries", {})
    for name in names:
        entries[name] = {"enabled": True}
    return config


def openai_model_catalog(model_id: str) -> dict[str, Any]:
    known = OPENAI_MODELS.get(
        model_id,
        {
            "id": model_id,
            "name": model_id,
            "contextWindow": 128_000,
            "maxTokens": 16_384,
        },
    )
    return {
        "id": known["id"],
        "name": known["name"],
        "reasoning": False,
        "input": ["text"],
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
        "contextWindow": known["contextWindow"],
        "contextTokens": known["contextWindow"],
        "maxTokens": known["maxTokens"],
    }


def normalize_agent_mode(agent_mode: str | None) -> str:
    mode = str(agent_mode or "single").strip().lower()
    if mode not in VALID_AGENT_MODES:
        raise ValueError(f"Invalid agent_mode {agent_mode!r}; expected one of {sorted(VALID_AGENT_MODES)}")
    return mode


def agent_container_paths(agent_id: str) -> dict[str, str]:
    return {
        "workspace": f"{CONTAINER_STATE_ROOT}/workspace-{agent_id}",
        "agentDir": f"{CONTAINER_STATE_ROOT}/agents/{agent_id}/agent",
    }


def multi_agent_tool_policy(agent_id: str) -> dict[str, list[str]]:
    if agent_id == "coordinator":
        return {
            "allow": [
                "sessions_list",
                "sessions_history",
                "sessions_send",
                "session_status",
            ],
            "deny": [
                "write",
                "edit",
                "apply_patch",
                "exec",
                "process",
                "read",
                "browser",
                "benchmark_verify",
            ],
        }
    if agent_id == "planner":
        return {
            "allow": ["read"],
            "deny": [
                "write",
                "edit",
                "apply_patch",
                "exec",
                "process",
                "browser",
                "benchmark_verify",
                "sessions_send",
                "sessions_spawn",
            ],
        }
    if agent_id == "coder":
        return {
            "allow": ["read", "write", "edit", "apply_patch", "exec", "process"],
            "deny": ["benchmark_verify", "sessions_send", "sessions_spawn"],
        }
    if agent_id == "verifier":
        return {
            "allow": ["read", "exec", "process", "benchmark_verify"],
            "deny": ["write", "edit", "apply_patch", "sessions_send", "sessions_spawn"],
        }
    raise ValueError(f"Unknown multi-agent role: {agent_id}")


def benchmark_harness_meta_path(state_dir: Path) -> Path:
    return state_dir / BENCHMARK_HARNESS_META_FILE


def write_benchmark_harness_metadata(state_dir: Path, agent_mode: str) -> Path:
    mode = normalize_agent_mode(agent_mode)
    state_dir.mkdir(parents=True, exist_ok=True)
    out = benchmark_harness_meta_path(state_dir)
    out.write_text(json.dumps({"agent_mode": mode}, indent=2) + "\n", encoding="utf-8")
    return out


def build_multi_agent_list(
    *,
    model_ref: str,
    skills: list[str],
) -> list[dict[str, Any]]:
    role_names = {
        "coordinator": "Coordinator",
        "planner": "Planner",
        "coder": "Coder",
        "verifier": "Verifier",
    }
    entries: list[dict[str, Any]] = []
    for agent_id in MULTI_AGENT_IDS:
        paths = agent_container_paths(agent_id)
        entry: dict[str, Any] = {
            "id": agent_id,
            "name": role_names[agent_id],
            "workspace": paths["workspace"],
            "agentDir": paths["agentDir"],
            "model": model_ref,
            "tools": multi_agent_tool_policy(agent_id),
        }
        if agent_id == "coordinator":
            entry["default"] = True
        if skills:
            entry["skills"] = skills
        entries.append(entry)
    return entries


def apply_agent_mode(
    config: dict[str, Any],
    *,
    agent_mode: str,
    model_ref: str,
    skills: list[str],
) -> dict[str, Any]:
    mode = normalize_agent_mode(agent_mode)
    if mode == "single":
        return config

    agents = config.setdefault("agents", {})
    defaults = agents.setdefault("defaults", {})
    defaults["workspace"] = "/workspace"
    agents["list"] = build_multi_agent_list(model_ref=model_ref, skills=skills)

    tools = config.setdefault("tools", {})
    # Both requester and target must match allow (see OpenClaw session-visibility).
    tools["agentToAgent"] = {
        "enabled": True,
        "allow": list(MULTI_AGENT_IDS),
    }
    sessions = tools.setdefault("sessions", {})
    sessions["visibility"] = "all"
    return config


def build_openclaw_config(
    cfg: dict[str, Any],
    state_dir: Path,
    *,
    agent_mode: str = "single",
) -> Path:
    agent_cfg = cfg.get("agent") or {}
    openclaw_cfg = cfg.get("openclaw") or {}
    model_ref = resolve_model_ref(cfg)
    timeout_seconds = int(
        openclaw_cfg.get("timeout_seconds", agent_cfg.get("timeout_seconds", 600))
    )
    timeout_seconds = min(timeout_seconds, MAX_AGENT_TIMEOUT_SECONDS)
    skills = agent_cfg.get("skills", [])

    if (cfg.get("model") or {}).get("provider") == "openai":
        openai_model_id = cfg["model"]["id"]
        api_key_env = cfg["model"].get("api_key_env", "OPENAI_API_KEY")
        load_dotenv(ROOT / ".env")
        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing {api_key_env}; add it to .env or export it.")
        config: dict[str, Any] = {
            "gateway": {"mode": "local"},
            "models": {
                "mode": "merge",
                "providers": {
                    "openai-chat": {
                        "baseUrl": "https://api.openai.com/v1",
                        "apiKey": api_key,
                        "api": "openai-completions",
                        "models": [
                            {
                                **openai_model_catalog(openai_model_id),
                                "compat": {
                                    "supportsTools": True,
                                    "requiresStringContent": True,
                                },
                            }
                        ],
                    }
                },
            },
            "agents": {
                "defaults": {
                    "workspace": "/workspace",
                    "model": {"primary": model_ref},
                    "reasoningDefault": "on",
                    "timeoutSeconds": timeout_seconds,
                    "skills": skills,
                    "sandbox": {"mode": "off"},
                    "compaction": {"notifyUser": True},
                }
            },
            "plugins": {
                "allow": ["benchmark-verify"],
                "entries": {
                    "benchmark-verify": {
                        "enabled": True,
                    },
                },
            },
        }
    else:
        model_cfg = cfg.get("model") or {}
        agent_max_tokens = int(
            agent_cfg.get("max_tokens", DEFAULT_LOCAL_MAX_TOKENS)
        )
        context_tokens = int(
            model_cfg.get("n_ctx", DEFAULT_LOCAL_CONTEXT_TOKENS)
        )
        server_cfg = cfg.get("server") or {}
        server_host = str(server_cfg.get("host", "127.0.0.1"))
        server_port = int(server_cfg.get("port", 8080))
        docker_host = (
            "host.docker.internal"
            if server_host in {"127.0.0.1", "localhost", "0.0.0.0"}
            else server_host
        )
        config = {
            "gateway": {"mode": "local"},
            "models": {
                "mode": "merge",
                "providers": {
                    "local": {
                        "baseUrl": f"http://{docker_host}:{server_port}/v1",
                        "apiKey": "local-key",
                        "api": "openai-completions",
                        "timeoutSeconds": 300,
                        "contextTokens": context_tokens,
                        "maxTokens": agent_max_tokens,
                        "models": [
                            {
                                "id": "qwen3.5-0.8b",
                                "name": "Qwen3.5 0.8B Local",
                                "input": ["text"],
                                "cost": {
                                    "input": 0,
                                    "output": 0,
                                    "cacheRead": 0,
                                    "cacheWrite": 0,
                                },
                                "contextWindow": context_tokens,
                                "contextTokens": context_tokens,
                                "maxTokens": agent_max_tokens,
                            }
                        ],
                    },
                },
            },
            "tools": {
                "profile": "coding",
                "toolSearch": False,
            },
            "agents": {
                "defaults": {
                    "workspace": "/workspace",
                    "model": {"primary": model_ref},
                    "reasoningDefault": "on",
                    "skipBootstrap": True,
                    "experimental": {"localModelLean": True},
                    "models": {model_ref: {"alias": "QwenLocal"}},
                    "timeoutSeconds": timeout_seconds,
                    "compaction": {"notifyUser": True},
                    "skills": skills,
                }
            },
            "skills": {
                "entries": {
                    skill: {"enabled": True} for skill in skills
                }
            },
            "plugins": {
                "allow": ["benchmark-verify"],
                "entries": {
                    "benchmark-verify": {
                        "enabled": True,
                    },
                },
            }
        }

    apply_project_skills(config)
    apply_agent_mode(
        config,
        agent_mode=agent_mode,
        model_ref=model_ref,
        skills=skills if isinstance(skills, list) else [],
    )
    state_dir.mkdir(parents=True, exist_ok=True)
    write_benchmark_harness_metadata(state_dir, agent_mode)
    out = state_dir / "openclaw.json"
    out.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    return out


def load_config(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix in {".yaml", ".yml"}:
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"Config root must be an object: {path}")
    return data


def is_openclaw_json(cfg: dict[str, Any]) -> bool:
    return "gateway" in cfg and "agents" in cfg and "openclaw" not in cfg


def apply_docker_gateway_defaults(
    config: dict[str, Any],
    *,
    bind: str,
    gateway_port: int,
    gateway_token: str | None = None,
) -> dict[str, Any]:
    gateway = config.setdefault("gateway", {})
    gateway["mode"] = "local"
    gateway["bind"] = bind
    control_ui = gateway.setdefault("controlUi", {})
    control_ui["allowedOrigins"] = [
        f"http://localhost:{gateway_port}",
        f"http://127.0.0.1:{gateway_port}",
    ]
    # Docker publishes the gateway to the host, so browser traffic is not container
    # localhost and normal device-identity pairing will block Control UI login.
    control_ui["allowInsecureAuth"] = True
    control_ui["dangerouslyDisableDeviceAuth"] = True
    # WSL/Docker users may open the UI via localhost, 127.0.0.1, or the host LAN IP.
    control_ui["dangerouslyAllowHostHeaderOriginFallback"] = True
    if gateway_token:
        auth = gateway.setdefault("auth", {})
        auth["mode"] = "token"
        auth["token"] = gateway_token
    return config


def write_openclaw_config(
    config_path: Path,
    state_dir: Path,
    *,
    bind: str,
    gateway_port: int,
    gateway_token: str | None = None,
    agent_mode: str = "single",
) -> Path:
    mode = normalize_agent_mode(agent_mode)
    token = gateway_token or default_gateway_token()
    cfg = load_config(config_path)
    if is_openclaw_json(cfg):
        config = apply_docker_gateway_defaults(
            cfg,
            bind=bind,
            gateway_port=gateway_port,
            gateway_token=token,
        )
        apply_project_skills(config)
        write_benchmark_harness_metadata(state_dir, mode)
        state_dir.mkdir(parents=True, exist_ok=True)
        out = state_dir / "openclaw.json"
        out.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        return out

    out = build_openclaw_config(cfg, state_dir, agent_mode=mode)
    config = json.loads(out.read_text(encoding="utf-8"))
    apply_docker_gateway_defaults(
        config,
        bind=bind,
        gateway_port=gateway_port,
        gateway_token=token,
    )
    apply_project_skills(config)
    write_benchmark_harness_metadata(state_dir, mode)
    out.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Benchmark YAML/JSON or OpenClaw JSON config")
    parser.add_argument(
        "--state-dir",
        type=Path,
        required=True,
        help="Directory to write openclaw.json into",
    )
    parser.add_argument("--bind", default="lan", help="Gateway bind mode (default: lan)")
    parser.add_argument(
        "--gateway-port",
        type=int,
        default=18789,
        help="Published gateway port for Control UI allowedOrigins",
    )
    parser.add_argument(
        "--gateway-token",
        default=None,
        help="Persist gateway.auth.token for Control UI / WebSocket auth",
    )
    parser.add_argument(
        "--agent-mode",
        default="single",
        choices=sorted(VALID_AGENT_MODES),
        help="Benchmark agent mode: single (default main agent) or multi (coordinator + roles)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.config.is_file():
        print(f"Config not found: {args.config}", file=sys.stderr)
        return 1
    try:
        out = write_openclaw_config(
            args.config,
            args.state_dir,
            bind=args.bind,
            gateway_port=args.gateway_port,
            gateway_token=args.gateway_token,
            agent_mode=args.agent_mode,
        )
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
