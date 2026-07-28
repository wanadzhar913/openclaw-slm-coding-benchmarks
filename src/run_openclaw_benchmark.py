#!/usr/bin/env python3
"""Orchestrate llama.cpp, OpenClaw gateway, and benchmark tasks."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from dotenv import load_dotenv

from schema import OpenClawRunResult
from utils.files import (
    load_yaml,
    is_openai_profile,
    resolve_profile,
)
from utils.server import (
    ensure_docker_available,
    is_local_model_server_healthy,
    server_probe_url,
    wait_for_local_model_server,
)
from utils.tokens import _usage_has_tokens, _normalized_output_tokens

ROOT = Path(__file__).resolve().parents[1]
OPENCLAW_IMAGE = os.environ.get("OPENCLAW_IMAGE", "openclaw-benchmark:2026.6.9")
OPENCLAW_ENSURE_IMAGE_SCRIPT = ROOT / "scripts" / "ensure_openclaw_image.sh"
AGENTS_TEMPLATE = ROOT / "configs" / "AGENTS.md"
TOOLS_TEMPLATE = ROOT / "configs" / "TOOLS.md"
LLAMA_START_SCRIPT = ROOT / "scripts" / "start_llama_cpp_server.sh"
OPENCLAW_SETUP_SCRIPT = ROOT / "scripts" / "setup_openclaw_agent.sh"
MAX_AGENT_TIMEOUT_SECONDS = 300
VALID_AGENT_MODES = frozenset({"single", "multi"})
OPENCLAW_GATEWAY_URL = os.environ.get(
    "OPENCLAW_GATEWAY_URL", "ws://127.0.0.1:18789"
)
BENCHMARK_ACTIVE_TASK_FILE = ".benchmark-active-task.json"
MULTI_AGENT_TASK_ROLES = ("planner", "coder", "verifier")
ROLE_AGENT_TEMPLATES = {
    "coordinator": ROOT / "configs" / "AGENTS.coordinator.md",
    "planner": ROOT / "configs" / "AGENTS.planner.md",
    "coder": ROOT / "configs" / "AGENTS.coder.md",
    "verifier": ROOT / "configs" / "AGENTS.verifier.md",
}


def resolve_agent_mode(cfg: dict[str, Any], cli_mode: str | None = None) -> str:
    mode = cli_mode or (cfg.get("openclaw") or {}).get("agent_mode") or "single"
    mode = str(mode).strip().lower()
    if mode not in VALID_AGENT_MODES:
        raise ValueError(f"Invalid agent_mode {mode!r}; expected one of {sorted(VALID_AGENT_MODES)}")
    return mode


BENCHMARK_HARNESS_META_FILE = "benchmark-harness.json"


def benchmark_harness_meta_path(state_dir: Path) -> Path:
    return state_dir / BENCHMARK_HARNESS_META_FILE


def read_installed_agent_mode(state_dir: Path) -> str:
    meta_path = benchmark_harness_meta_path(state_dir)
    if meta_path.is_file():
        installed = json.loads(meta_path.read_text(encoding="utf-8"))
        mode = str(installed.get("agent_mode") or "single").strip().lower()
        if mode in VALID_AGENT_MODES:
            return mode

    openclaw_json = state_dir / "openclaw.json"
    if openclaw_json.is_file():
        installed = json.loads(openclaw_json.read_text(encoding="utf-8"))
        benchmark = installed.get("benchmark") or {}
        mode = str(benchmark.get("agent_mode") or "single").strip().lower()
        if mode in VALID_AGENT_MODES:
            return mode
    return "single"


def validate_installed_agent_mode(state_dir: Path, requested_mode: str) -> None:
    installed_mode = read_installed_agent_mode(state_dir)
    if installed_mode != requested_mode:
        raise RuntimeError(
            f"OpenClaw state at {state_dir} was configured for agent_mode={installed_mode!r}, "
            f"but this run requested agent_mode={requested_mode!r}. "
            "Re-run without --skip-setup or run setup_openclaw_agent.sh with the matching mode."
        )


def resolve_entry_agent_id(agent_mode: str) -> str:
    return "coordinator" if agent_mode == "multi" else "main"


def build_coordinator_message(
    workspace: Path, container_workspace: PurePosixPath = PurePosixPath("/workspace")
) -> str:
    task_md = (workspace / "TASK.md").read_text(encoding="utf-8").strip()
    if not task_md:
        raise RuntimeError(f"Task message is empty: {workspace / 'TASK.md'}")
    checks_path = f"{container_workspace}/TASK_CHECKS.json"
    task_id = container_workspace.name
    return (
        "You are the benchmark coordinator. "
        f"The shared task project is mounted at {container_workspace} for every role.\n"
        f"Task checks file: {checks_path}\n\n"
        f"Task brief from {container_workspace}/TASK.md:\n\n{task_md}\n\n"
        "When delegating with sessions_send, repeat the exact shared task path in every message. "
        "Tell each role to read file paths only (never pass a directory to read):\n"
        f"- planner: read {container_workspace}/TASK.md, then any existing files under "
        f"{container_workspace}/, and return a numbered plan\n"
        f"- coder: read {container_workspace}/TASK.md, implement under {container_workspace}/. "
        f"The coder workspace also has a symlink `{task_id}/` pointing at the shared task; "
        f"use either `{task_id}/file.py` or `{container_workspace}/file.py` for all "
        f"read/write/edit/exec paths\n"
        f"- verifier: read {container_workspace}/TASK.md, inspect files under "
        f"{container_workspace}/, and call "
        f'benchmark_verify({{ checks_path: "{checks_path}" }})\n\n'
        "Delegate with sessions_send to planner, then coder, then verifier. "
        "Follow your AGENTS.md workflow, including at most one coder/verifier retry on failure. "
        "When the verifier confirms all checks passed, stop immediately with a brief summary."
    )


def write_benchmark_active_task(
    state_dir: Path,
    *,
    task_id: str,
    container_workspace: PurePosixPath,
) -> Path:
    gateway_workspace = state_dir / "workspace"
    gateway_workspace.mkdir(parents=True, exist_ok=True)
    active_task = {
        "task_id": task_id,
        "task_path": str(container_workspace),
        "checks_path": f"{container_workspace}/TASK_CHECKS.json",
    }
    path = gateway_workspace / BENCHMARK_ACTIVE_TASK_FILE
    path.write_text(json.dumps(active_task, indent=2) + "\n", encoding="utf-8")
    return path


def _replace_symlink(link: Path, target: Path) -> None:
    if link.is_symlink() or link.exists():
        if link.is_symlink() and link.resolve() == target.resolve():
            return
        if link.is_dir() and not link.is_symlink():
            raise RuntimeError(f"Cannot replace non-symlink directory with symlink: {link}")
        link.unlink()
    link.symlink_to(target, target_is_directory=target.is_dir())


def prepare_multi_agent_task_links(
    state_dir: Path,
    workspace: Path,
    *,
    task_id: str,
    container_workspace: PurePosixPath,
) -> None:
    """Expose the shared task tree to role persona workspaces and benchmark_verify."""
    write_benchmark_active_task(
        state_dir,
        task_id=task_id,
        container_workspace=container_workspace,
    )
    task_host = workspace.resolve()
    for role in MULTI_AGENT_TASK_ROLES:
        role_dir = state_dir / f"workspace-{role}"
        role_dir.mkdir(parents=True, exist_ok=True)
        _replace_symlink(role_dir / task_id, task_host)


def multi_agent_container_workspace(workspace: Path, state_dir: Path) -> PurePosixPath:
    """Map a task directory into the workspace root mounted by the gateway."""
    gateway_workspace = (state_dir / "workspace").resolve()
    try:
        relative_workspace = workspace.resolve().relative_to(gateway_workspace)
    except ValueError as exc:
        raise RuntimeError(
            "Multi-agent workspaces must be inside the gateway workspace "
            f"{gateway_workspace}; got {workspace.resolve()}."
        ) from exc
    return PurePosixPath("/workspace") / relative_workspace.as_posix()


def resolve_gateway_container_id() -> str:
    """Return the running Compose gateway container used for shared networking."""
    proc = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            "docker-compose.yml",
            "-f",
            "docker-compose.extra.yml",
            "ps",
            "-q",
            "openclaw-gateway",
        ],
        cwd=ROOT / "openclaw",
        capture_output=True,
        text=True,
    )
    container_id = proc.stdout.strip()
    if proc.returncode != 0 or not container_id:
        details = proc.stderr.strip() or "gateway container is not running"
        raise RuntimeError(f"Could not resolve OpenClaw gateway container: {details}")
    return container_id


def resolve_gateway_token(state_dir: Path) -> str:
    openclaw_json = state_dir / "openclaw.json"
    if openclaw_json.is_file():
        installed = json.loads(openclaw_json.read_text(encoding="utf-8"))
        token = ((installed.get("gateway") or {}).get("auth") or {}).get("token")
        if token:
            return str(token)
    env_token = os.environ.get("OPENCLAW_GATEWAY_TOKEN")
    if env_token:
        return env_token
    raise RuntimeError(
        f"Missing gateway token for multi-agent run; expected gateway.auth.token in {openclaw_json}"
    )


def state_dir_for_profile(profile: str) -> Path:
    return ROOT / ".openclaw" / profile


def default_task_workspaces_dir(profile: str) -> Path:
    return state_dir_for_profile(profile) / "workspace"


def ensure_local_model_file(cfg: dict[str, Any]) -> None:
    model_cfg = cfg.get("model") or {}
    model_path = ROOT / str(model_cfg.get("path", ""))
    if model_cfg.get("path") and not model_path.exists():
        raise RuntimeError(
            f"Local model file not found: {model_path}. "
            "Download it with: bash scripts/download_models.sh q4"
        )


def start_local_model_server(config_path: Path) -> subprocess.Popen[str]:
    if not LLAMA_START_SCRIPT.is_file():
        raise RuntimeError(f"Missing start script: {LLAMA_START_SCRIPT}")
    return subprocess.Popen(
        ["bash", str(LLAMA_START_SCRIPT), str(config_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def ensure_local_model_server(cfg: dict[str, Any], config_path: Path) -> subprocess.Popen[str] | None:
    if is_openai_profile(cfg):
        return None

    ensure_local_model_file(cfg)
    if is_local_model_server_healthy(cfg):
        print(f"Local model server already running at {server_probe_url(cfg)}")
        return None

    print(f"Starting llama.cpp server for {config_path.name}...")
    proc = start_local_model_server(config_path)
    try:
        wait_for_local_model_server(cfg)
    except RuntimeError as exc:
        if proc.poll() is None:
            proc.terminate()
        if proc.stdout is not None:
            tail = proc.stdout.read()[-1000:]
            if tail.strip():
                raise RuntimeError(f"{exc}\nllama.cpp output:\n{tail}") from exc
        raise
    return proc


def ensure_openclaw_image() -> None:
    ensure_docker_available()
    proc = subprocess.run(
        ["docker", "image", "inspect", OPENCLAW_IMAGE],
        capture_output=True,
    )
    if proc.returncode == 0:
        return
    if not OPENCLAW_ENSURE_IMAGE_SCRIPT.is_file():
        raise RuntimeError(f"Missing image ensure script: {OPENCLAW_ENSURE_IMAGE_SCRIPT}")
    env = os.environ.copy()
    env["OPENCLAW_IMAGE"] = OPENCLAW_IMAGE
    subprocess.run(
        ["bash", str(OPENCLAW_ENSURE_IMAGE_SCRIPT)],
        check=True,
        cwd=ROOT,
        env=env,
    )


def ensure_openclaw_gateway(
    cfg: dict[str, Any],
    config_path: Path,
    *,
    agent_mode: str = "single",
    skip_setup: bool = False,
) -> Path:
    profile = resolve_profile(cfg)
    config_path = config_path.resolve()
    state_dir = state_dir_for_profile(profile)

    if skip_setup:
        if not (state_dir / "openclaw.json").is_file():
            raise RuntimeError(
                f"OpenClaw state not found at {state_dir}. "
                f"Run without --skip-setup or execute: bash scripts/setup_openclaw_agent.sh {profile} {config_path} {agent_mode}"
            )
        validate_installed_agent_mode(state_dir, agent_mode)
        print(f"Skipping OpenClaw setup; using existing state at {state_dir}")
        return state_dir

    if not OPENCLAW_SETUP_SCRIPT.is_file():
        raise RuntimeError(f"Missing setup script: {OPENCLAW_SETUP_SCRIPT}")
    if not config_path.is_file():
        raise RuntimeError(f"Missing benchmark config: {config_path}")

    print(
        f"Starting OpenClaw gateway (profile={profile}, config={config_path.name}, agent_mode={agent_mode})..."
    )
    env = os.environ.copy()
    env["OPENCLAW_AGENT_MODE"] = agent_mode
    subprocess.run(
        ["bash", str(OPENCLAW_SETUP_SCRIPT), profile, str(config_path), agent_mode],
        check=True,
        cwd=ROOT,
        env=env,
    )
    if not (state_dir / "openclaw.json").is_file():
        raise RuntimeError(f"OpenClaw setup completed but config was not written to {state_dir}")
    validate_installed_agent_mode(state_dir, agent_mode)
    return state_dir


def resolve_model_ref(cfg: dict[str, Any], state_dir: Path | None = None) -> str:
    if state_dir is not None:
        openclaw_json = state_dir / "openclaw.json"
        if openclaw_json.is_file():
            installed = json.loads(openclaw_json.read_text(encoding="utf-8"))
            primary = ((installed.get("agents") or {}).get("defaults") or {}).get("model", {}).get("primary")
            if primary:
                return str(primary)

    openclaw_cfg = cfg.get("openclaw") or {}
    if openclaw_cfg.get("model"):
        return str(openclaw_cfg["model"])

    model = cfg.get("model") or {}
    if model.get("provider") == "openai":
        return f"openai-chat/{model['id']}"
    return "local/qwen3.5-0.8b"


def reset_workspace(workspace: Path) -> None:
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True, exist_ok=True)


def prepare_workspace(
    workspace: Path,
    task: dict[str, Any],
    *,
    agent_cfg: dict[str, Any] | None = None,
    agent_mode: str = "single",
) -> None:
    workspace.mkdir(parents=True, exist_ok=True)

    if agent_mode == "multi":
        agents_md = (
            "This workspace holds the benchmark task files mounted at /workspace. "
            "Role-specific agents (planner, coder, verifier) are configured separately; "
            "the coordinator orchestrates them via sessions_send.\n"
        )
    else:
        agents_md = AGENTS_TEMPLATE.read_text(encoding="utf-8") if AGENTS_TEMPLATE.exists() else ""
        extra = (agent_cfg or {}).get("system_prompt")
        if extra:
            agents_md = agents_md.strip() + "\n\n## Profile Instructions\n\n" + str(extra).strip() + "\n"
    (workspace / "AGENTS.md").write_text(agents_md, encoding="utf-8")

    if TOOLS_TEMPLATE.exists():
        shutil.copy2(TOOLS_TEMPLATE, workspace / "TOOLS.md")

    complexity = str(task.get("complexity", "unknown")).lower()
    task_prompt = str(task["prompt"]).strip()
    if agent_mode == "multi":
        harness_instruction = (
            "Benchmark harness instruction:\n"
            "Complete the task as described. The coordinator will delegate planning, "
            "implementation, and verification to dedicated role agents.\n"
        )
    else:
        harness_instruction = (
            "Benchmark harness instruction:\n"
            "First complete the task exactly as requested. Do not run verification before "
            "making the required changes. After the task-specific verification command "
            "succeeds, call benchmark_verify once. If benchmark_verify reports all checks "
            "passed, stop immediately with a concise final summary.\n"
        )
    task_prompt = f"Task complexity: {complexity}\n\n{task_prompt}\n\n{harness_instruction}"
    (workspace / "TASK.md").write_text(task_prompt, encoding="utf-8")

    checks_payload = {
        "task_id": task.get("id"),
        "success_checks": task.get("success_checks", []),
    }
    (workspace / "TASK_CHECKS.json").write_text(
        json.dumps(checks_payload, indent=2) + "\n",
        encoding="utf-8",
    )

    for rel, content in (task.get("setup_files") or {}).items():
        path = workspace / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(content), encoding="utf-8")


def normalize_openclaw_response(response: dict[str, Any]) -> dict[str, Any]:
    """Unwrap gateway JSON that nests agent output under result."""
    if not response:
        return response
    result = response.get("result")
    if isinstance(result, dict) and any(key in result for key in ("payloads", "meta", "text")):
        normalized = dict(response)
        normalized.update(result)
        return normalized
    return response


def extract_usage(response: dict[str, Any]) -> tuple[int, int, int]:
    response = normalize_openclaw_response(response)
    meta = response.get("meta") or {}
    agent_meta = meta.get("agentMeta") or {}
    usage = agent_meta.get("usage") or response.get("usage") or meta.get("usage") or {}
    prompt = int(
        usage.get("prompt_tokens")
        or usage.get("promptTokens")
        or usage.get("input")
        or usage.get("input_tokens")
        or 0
    )
    completion = int(
        usage.get("completion_tokens")
        or usage.get("completionTokens")
        or usage.get("output")
        or usage.get("output_tokens")
        or 0
    )
    total = int(usage.get("total_tokens") or usage.get("totalTokens") or usage.get("total") or prompt + completion)
    return prompt, completion, total


OPENCLAW_CONTAINER_STATE_ROOT = Path("/home/node/.openclaw")
OPENCLAW_TRANSCRIPT_ARTIFACT_PROVIDER = "openclaw"
OPENCLAW_TRANSCRIPT_ONLY_MODELS = frozenset({"delivery-mirror", "gateway-injected"})


def resolve_openclaw_session_file_path(session_file: str, state_dir: Path) -> Path | None:
    raw = session_file.strip()
    if not raw:
        return None

    candidate = Path(raw)
    if candidate.is_absolute():
        try:
            relative = candidate.relative_to(OPENCLAW_CONTAINER_STATE_ROOT)
            host_path = state_dir / relative
            if host_path.is_file():
                return host_path
        except ValueError:
            pass
        if candidate.is_file():
            return candidate
        return None

    host_path = state_dir / candidate
    return host_path if host_path.is_file() else None


def count_llm_rounds_from_session_transcript(session_file: Path) -> int:
    rounds = 0
    for line in session_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = parsed.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        provider = message.get("provider")
        model = message.get("model")
        if (
            provider == OPENCLAW_TRANSCRIPT_ARTIFACT_PROVIDER
            and isinstance(model, str)
            and model in OPENCLAW_TRANSCRIPT_ONLY_MODELS
        ):
            continue
        usage = message.get("usage")
        if isinstance(usage, dict) and _usage_has_tokens(usage):
            rounds += 1
    return rounds


def estimate_llm_rounds_from_usage(agent_meta: dict[str, Any]) -> int:
    usage = agent_meta.get("usage")
    last_call_usage = agent_meta.get("lastCallUsage")
    if not isinstance(usage, dict) or not isinstance(last_call_usage, dict):
        return 0

    accumulated_output = _normalized_output_tokens(usage)
    last_output = _normalized_output_tokens(last_call_usage)
    if accumulated_output <= 0 or last_output <= 0:
        return 0
    return max(1, round(accumulated_output / last_output))


def extract_llm_rounds(response: dict[str, Any], *, state_dir: Path | None = None) -> int:
    response = normalize_openclaw_response(response)
    meta = response.get("meta") or {}
    agent_meta = meta.get("agentMeta") or {}
    if not isinstance(agent_meta, dict):
        agent_meta = {}

    for source in (meta, agent_meta):
        if not isinstance(source, dict):
            continue
        for key in ("llmRounds", "llm_rounds", "modelRounds", "model_rounds", "runLoopIterations"):
            value = source.get(key)
            if isinstance(value, int) and value >= 0:
                return value

    session_file = agent_meta.get("sessionFile")
    if isinstance(session_file, str) and state_dir is not None:
        resolved = resolve_openclaw_session_file_path(session_file, state_dir)
        if resolved is not None:
            rounds = count_llm_rounds_from_session_transcript(resolved)
            if rounds > 0:
                return rounds

    return estimate_llm_rounds_from_usage(agent_meta)


def extract_openclaw_meta(response: dict[str, Any]) -> dict[str, Any]:
    response = normalize_openclaw_response(response)
    meta = response.get("meta") or {}
    tool_summary = meta.get("toolSummary") or {}
    completion = meta.get("completion") or {}
    execution_trace = meta.get("executionTrace")
    error = meta.get("error") or {}
    error_kind = error.get("kind") if isinstance(error, dict) else ""
    timeout_phase = str(meta.get("timeoutPhase") or "")
    stop_reason = (
        meta.get("stopReason")
        or completion.get("stopReason")
        or completion.get("finishReason")
        or ""
    )
    final_assistant_text = (
        meta.get("finalAssistantVisibleText")
        or meta.get("finalAssistantRawText")
        or response.get("text")
        or ""
    )
    tool_names = tool_summary.get("tools") or []
    return {
        "tool_calls": int(tool_summary.get("calls") or 0),
        "tool_failures": int(tool_summary.get("failures") or 0),
        "tool_names": [str(name) for name in tool_names],
        "execution_trace": execution_trace if isinstance(execution_trace, dict) else None,
        "stop_reason": str(stop_reason),
        "final_assistant_text": str(final_assistant_text),
        "timeout_phase": timeout_phase,
        "error_kind": str(error_kind or ""),
    }


def extract_transcript(response: dict[str, Any]) -> list[dict[str, Any]]:
    response = normalize_openclaw_response(response)
    transcript: list[dict[str, Any]] = []
    for item in response.get("payloads") or []:
        if isinstance(item, dict):
            text = item.get("text") or item.get("content")
            if text:
                transcript.append({"role": "assistant", "content": str(text)})
    if not transcript and response.get("text"):
        transcript.append({"role": "assistant", "content": str(response["text"])})
    return transcript


def parse_openclaw_response(stdout: str) -> dict[str, Any] | None:
    stdout = stdout.strip()
    if not stdout:
        return None
    try:
        parsed = json.loads(stdout)
    except json.JSONDecodeError:
        parsed = None
        for line in reversed(stdout.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    parsed = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if parsed is None:
            return None
    return normalize_openclaw_response(parsed) if isinstance(parsed, dict) else parsed


VERIFIER_PASS_MARKERS = (
    "all benchmark checks passed",
    "all checks passed",
)


def transcript_indicates_verifier_pass(
    transcript: list[dict[str, Any]],
    final_assistant_text: str = "",
) -> bool:
    for item in transcript:
        content = str(item.get("content", "")).lower()
        if any(marker in content for marker in VERIFIER_PASS_MARKERS):
            return True
    final_text = final_assistant_text.lower()
    return any(marker in final_text for marker in VERIFIER_PASS_MARKERS)


def did_openclaw_timeout(
    *,
    openclaw_meta: dict[str, Any],
    transcript: list[dict[str, Any]],
    stderr: str,
) -> bool:
    if openclaw_meta.get("timeout_phase"):
        return True
    if "embedded run timeout" in stderr or "Request was aborted" in stderr:
        return True
    return any(
        "Request timed out before a response was generated" in str(item.get("content", ""))
        for item in transcript
    )


def did_openclaw_finish_cleanly(openclaw_meta: dict[str, Any], transcript: list[dict[str, Any]]) -> bool:
    if openclaw_meta.get("error_kind"):
        return False
    return not any(
        "Agent couldn't generate a response" in str(item.get("content", ""))
        for item in transcript
    )


def run_openclaw_task(
    *,
    workspace: Path,
    state_dir: Path,
    cfg: dict[str, Any],
    task_id: str,
    profile: str,
    agent_mode: str = "single",
    agent_id: str = "main",
    message: str | None = None,
) -> OpenClawRunResult:
    load_dotenv(ROOT / ".env")

    agent_cfg = cfg.get("agent") or {}
    openclaw_cfg = cfg.get("openclaw") or {}
    requested_timeout_seconds = int(
        openclaw_cfg.get("timeout_seconds", agent_cfg.get("timeout_seconds", 600))
    )
    timeout_seconds = min(requested_timeout_seconds, MAX_AGENT_TIMEOUT_SECONDS)
    if timeout_seconds < requested_timeout_seconds:
        print(
            f"    capping agent timeout at {timeout_seconds}s "
            f"(requested {requested_timeout_seconds}s)",
            flush=True,
        )
    model_ref = resolve_model_ref(cfg, state_dir)
    session_key = f"bench-{profile}-{task_id}-{agent_id}"

    if is_openai_profile(cfg):
        api_key_env = cfg["model"].get("api_key_env", "OPENAI_API_KEY")
        if not os.environ.get(api_key_env):
            raise RuntimeError(f"Missing {api_key_env}; add it to .env or export it.")

    ensure_openclaw_image()

    container_workspace_mount = workspace.resolve()
    gateway_container_id: str | None = None
    if agent_mode == "multi":
        multi_agent_container_workspace(workspace, state_dir)
        container_workspace_mount = (state_dir / "workspace").resolve()
        gateway_container_id = resolve_gateway_container_id()

    docker_cmd = [
        "docker",
        "run",
        "--rm",
        "-v",
        f"{container_workspace_mount}:/workspace",
        "-v",
        f"{state_dir.resolve()}:/home/node/.openclaw",
    ]
    if agent_mode == "multi":
        docker_cmd.extend(
            [
                "--network",
                f"container:{gateway_container_id}",
                "-e",
                f"OPENCLAW_GATEWAY_URL={OPENCLAW_GATEWAY_URL}",
                "-e",
                f"OPENCLAW_GATEWAY_TOKEN={resolve_gateway_token(state_dir)}",
            ]
        )
    else:
        docker_cmd.extend(["--add-host", "host.docker.internal:host-gateway"])
    for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL"):
        if os.environ.get(key):
            docker_cmd.extend(["-e", f"{key}={os.environ[key]}"])

    task_message = message
    if task_message is None:
        task_message = (workspace / "TASK.md").read_text(encoding="utf-8").strip()
    if not task_message:
        raise RuntimeError(f"Task message is empty: {workspace / 'TASK.md'}")

    agent_cmd = [
        OPENCLAW_IMAGE,
        "node",
        "openclaw.mjs",
        "agent",
    ]
    if agent_mode != "multi":
        agent_cmd.append("--local")
    agent_cmd.extend(
        [
            "--agent",
            agent_id,
            "--model",
            model_ref,
            "--session-key",
            session_key,
            "--message",
            task_message,
            "--json",
            "--timeout",
            str(timeout_seconds),
        ]
    )
    docker_cmd.extend(agent_cmd)

    start = time.perf_counter()
    proc = subprocess.run(docker_cmd, capture_output=True, text=True, timeout=timeout_seconds + 60)
    wall_time_s = round(time.perf_counter() - start, 3)

    response = parse_openclaw_response(proc.stdout)
    prompt_tokens = completion_tokens = total_tokens = 0
    transcript: list[dict[str, Any]] = []
    openclaw_meta = extract_openclaw_meta(response or {})
    completed = proc.returncode == 0

    if response:
        prompt_tokens, completion_tokens, total_tokens = extract_usage(response)
        transcript = extract_transcript(response)
        openclaw_meta = extract_openclaw_meta(response)
        if not transcript and openclaw_meta["final_assistant_text"]:
            transcript = [
                {"role": "assistant", "content": openclaw_meta["final_assistant_text"]},
            ]
        meta = response.get("meta") or {}
        if meta.get("durationMs"):
            wall_time_s = round(float(meta["durationMs"]) / 1000.0, 3)
        completed = completed and bool(transcript or response.get("payloads"))

    timed_out = did_openclaw_timeout(
        openclaw_meta=openclaw_meta,
        transcript=transcript,
        stderr=proc.stderr,
    )
    clean_finish = did_openclaw_finish_cleanly(openclaw_meta, transcript)
    completed = completed and clean_finish and not timed_out

    return OpenClawRunResult(
        wall_time_s=wall_time_s,
        exit_code=proc.returncode,
        completed=completed,
        timed_out=timed_out,
        timeout_phase=openclaw_meta["timeout_phase"],
        error_kind=openclaw_meta["error_kind"],
        agent_id=agent_id,
        llm_rounds=extract_llm_rounds(response, state_dir=state_dir) if response else 0,
        tool_calls=openclaw_meta["tool_calls"],
        tool_failures=openclaw_meta["tool_failures"],
        tool_names=openclaw_meta["tool_names"],
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        stop_reason=openclaw_meta["stop_reason"],
        final_assistant_text=openclaw_meta["final_assistant_text"],
        execution_trace=openclaw_meta["execution_trace"],
        transcript=transcript,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


def run_checks(
    workspace: Path, checks: list[dict[str, Any]]
) -> tuple[bool, list[str], int, int]:
    details: list[str] = []
    ok = True
    passed_count = 0
    for check in checks:
        ctype = check["type"]
        try:
            if ctype == "file_exists":
                passed = (workspace / check["path"]).exists()
            elif ctype == "file_contains":
                text = (workspace / check["path"]).read_text(encoding="utf-8")
                passed = check["substring"] in text
            elif ctype == "command_succeeds":
                proc = subprocess.run(
                    check["command"],
                    shell=True,
                    cwd=workspace,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                passed = proc.returncode == 0
                if not passed:
                    details.append((proc.stderr or proc.stdout or "")[:300])
            elif ctype == "command_output_contains":
                proc = subprocess.run(
                    check["command"],
                    shell=True,
                    cwd=workspace,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                out = (proc.stdout or "") + (proc.stderr or "")
                passed = check["substring"] in out
            else:
                passed = False
                details.append(f"Unknown check type: {ctype}")

            if passed:
                passed_count += 1
                details.append(f"PASSED: {ctype}")
            else:
                ok = False
                details.append(f"FAILED: {ctype} {check}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            details.append(f"ERROR {ctype}: {exc}")
    return ok, details, len(checks), passed_count


def task_sort_key(path: Path) -> tuple[int, str]:
    complexity_order = {"low": 0, "simple": 0, "medium": 1, "high": 2, "complex": 2}
    task = load_yaml(path)
    return complexity_order.get(str(task.get("complexity", "medium")), 1), path.name


def safe_result_part(value: Any) -> str:
    text = str(value or "unknown").strip().lower()
    chars = [char if char.isalnum() else "_" for char in text]
    slug = "_".join("".join(chars).split("_"))
    return slug or "unknown"


def build_result_profile(
    config_path: Path,
    task_files: list[Path],
    agent_mode: str,
) -> tuple[str, str]:
    config_stem = safe_result_part(config_path.stem)
    mode_part = safe_result_part(agent_mode)
    if len(task_files) == 1:
        task = load_yaml(task_files[0])
        task_id = safe_result_part(task.get("id"))
        complexity = safe_result_part(task.get("complexity"))
        result_profile = f"{config_stem}__{mode_part}__{task_id}__{complexity}"
        description = (
            f"{config_path.name} / {task.get('id')} ({task.get('complexity', 'unknown')}) "
            f"[{agent_mode}]"
        )
        return result_profile, description

    result_profile = f"{config_stem}__{mode_part}__all_tasks"
    description = f"{config_path.name} / all tasks ({len(task_files)} tasks) [{agent_mode}]"
    return result_profile, description


def run_profile(
    config_path: Path,
    tasks_dir: Path,
    results_dir: Path,
    *,
    agent_mode: str = "single",
    workspaces_dir: Path | None = None,
    ephemeral_workspaces: bool = False,
    task_id_filter: str | None = None,
    skip_setup: bool = False,
) -> dict[str, Any]:
    config_path = config_path.resolve()
    tasks_dir = tasks_dir.resolve()
    results_dir = results_dir.resolve()
    cfg = load_yaml(config_path)
    profile = resolve_profile(cfg)
    agent_mode = resolve_agent_mode(cfg, agent_mode)
    entry_agent_id = resolve_entry_agent_id(agent_mode)

    ensure_docker_available()
    llama_proc: subprocess.Popen[str] | None = None
    try:
        llama_proc = ensure_local_model_server(cfg, config_path)
        state_dir = ensure_openclaw_gateway(
            cfg,
            config_path,
            agent_mode=agent_mode,
            skip_setup=skip_setup,
        )

        task_files = sorted(tasks_dir.glob("*.yaml"), key=task_sort_key)
        if task_id_filter:
            task_files = [path for path in task_files if load_yaml(path)["id"] == task_id_filter]
            if not task_files:
                raise ValueError(f"Task not found: {task_id_filter}")
        result_profile, result_description = build_result_profile(config_path, task_files, agent_mode)
        results_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n=== Profile: {result_profile} (OpenClaw, agent_mode={agent_mode}) ===")
        run_results: list[dict[str, Any]] = []
        profile_workspaces_dir = (
            default_task_workspaces_dir(profile)
            if workspaces_dir is None
            else workspaces_dir / profile
        )
        profile_workspaces_dir.mkdir(parents=True, exist_ok=True)

        for task_file in task_files:
            task = load_yaml(task_file)
            task_id = str(task["id"])
            if ephemeral_workspaces:
                workspace = profile_workspaces_dir / f".tmp_{task_id}_{int(time.time())}"
                reset_workspace(workspace)
            else:
                workspace = profile_workspaces_dir / task_id
                reset_workspace(workspace)
            prepare_workspace(
                workspace,
                task,
                agent_cfg=cfg.get("agent") or {},
                agent_mode=agent_mode,
            )
            container_workspace = multi_agent_container_workspace(workspace, state_dir)
            if agent_mode == "multi":
                prepare_multi_agent_task_links(
                    state_dir,
                    workspace,
                    task_id=task_id,
                    container_workspace=container_workspace,
                )

            print(f"  Task: {task_id} ...", flush=True)
            print(f"    workspace={workspace}", flush=True)
            print(f"    entry_agent={entry_agent_id}", flush=True)
            task_message = (
                build_coordinator_message(
                    workspace,
                    container_workspace=container_workspace,
                )
                if agent_mode == "multi"
                else None
            )
            metrics = run_openclaw_task(
                workspace=workspace,
                state_dir=state_dir,
                cfg=cfg,
                task_id=task_id,
                profile=profile,
                agent_mode=agent_mode,
                agent_id=entry_agent_id,
                message=task_message,
            )
            success, check_details, checks_total, checks_passed_count = run_checks(
                workspace, task.get("success_checks", [])
            )
            checks_path = workspace / "TASK_CHECKS.json"
            verifier_confirmed = agent_mode == "multi" and transcript_indicates_verifier_pass(
                metrics.transcript,
                metrics.final_assistant_text,
            )
            agent_completed_effective = metrics.completed or verifier_confirmed
            tps = (
                round(metrics.completion_tokens / metrics.wall_time_s, 2)
                if metrics.wall_time_s > 0 and metrics.completion_tokens
                else 0
            )
            workspace_path = (
                str(workspace.relative_to(ROOT))
                if workspace.is_relative_to(ROOT)
                else str(workspace)
            )
            task_success = success and agent_completed_effective and not metrics.timed_out
            entry = {
                "profile": result_profile,
                "model_profile": profile,
                "agent_mode": agent_mode,
                "entry_agent_id": entry_agent_id,
                "config_stem": config_path.stem,
                "task_id": task_id,
                "complexity": task.get("complexity"),
                "executor": "openclaw-docker",
                "workspace_path": workspace_path,
                "wall_time_s": metrics.wall_time_s,
                "llm_rounds": metrics.llm_rounds,
                "tool_calls": metrics.tool_calls,
                "tool_failures": metrics.tool_failures,
                "tool_names": metrics.tool_names,
                "prompt_tokens": metrics.prompt_tokens,
                "completion_tokens": metrics.completion_tokens,
                "total_tokens": metrics.total_tokens,
                "tokens_per_sec": tps,
                "agent_completed": metrics.completed,
                "verifier_confirmed": verifier_confirmed,
                "agent_completed_effective": agent_completed_effective,
                "checks_path": str(checks_path),
                "agent_timed_out": metrics.timed_out,
                "timeout_phase": metrics.timeout_phase,
                "agent_error_kind": metrics.error_kind,
                "openclaw_exit_code": metrics.exit_code,
                "checks_passed": success,
                "checks_total": checks_total,
                "checks_passed_count": checks_passed_count,
                "check_success_rate": round(
                    checks_passed_count / max(checks_total, 1),
                    3,
                ),
                "task_success": task_success,
                "stop_reason": metrics.stop_reason,
                "final_assistant_text": metrics.final_assistant_text,
                "execution_trace": metrics.execution_trace,
                "check_details": check_details,
                "transcript": metrics.transcript,
                "openclaw_stdout": metrics.stdout[-2000:] if metrics.stdout else "",
                "openclaw_stderr": metrics.stderr[-2000:] if metrics.stderr else "",
            }
            run_results.append(entry)
            print(
                f"    time={metrics.wall_time_s}s task_success={task_success} "
                f"checks={success} agent_completed={metrics.completed} "
                f"verifier_confirmed={verifier_confirmed} timed_out={metrics.timed_out} "
                f"exit={metrics.exit_code} tools={metrics.tool_calls} tps={tps}",
                flush=True,
            )
            if agent_mode == "multi":
                container_checks_path = multi_agent_container_workspace(workspace, state_dir)
                print(
                    f"    checks_path={container_checks_path}/TASK_CHECKS.json",
                    flush=True,
                )
            if metrics.exit_code != 0:
                diagnostic = (metrics.stderr or metrics.stdout or "").strip()
                if diagnostic:
                    print(f"    openclaw error: {diagnostic[:500]}", flush=True)
            if ephemeral_workspaces:
                shutil.rmtree(workspace, ignore_errors=True)
    finally:
        if llama_proc is not None and llama_proc.poll() is None:
            print("Stopping llama.cpp server started by orchestrator...")
            llama_proc.terminate()
            try:
                llama_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                llama_proc.kill()

    summary = {
        "profile": result_profile,
        "model_profile": profile,
        "agent_mode": agent_mode,
        "entry_agent_id": entry_agent_id,
        "description": result_description,
        "model_description": cfg.get("description", ""),
        "executor": "openclaw-docker",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "config": str(config_path.relative_to(ROOT) if config_path.is_relative_to(ROOT) else config_path),
        "tasks": run_results,
        "aggregate": {
            "total_wall_time_s": round(sum(item["wall_time_s"] for item in run_results), 3),
            "avg_wall_time_s": round(
                sum(item["wall_time_s"] for item in run_results) / max(len(run_results), 1),
                3,
            ),
            "task_success_rate": round(
                sum(1 for item in run_results if item["task_success"]) / max(len(run_results), 1),
                3,
            ),
            "total_checks": sum(item["checks_total"] for item in run_results),
            "total_checks_passed": sum(item["checks_passed_count"] for item in run_results),
            "check_success_rate": round(
                sum(item["checks_passed_count"] for item in run_results)
                / max(sum(item["checks_total"] for item in run_results), 1),
                3,
            ),
            "avg_tokens_per_sec": round(
                sum(item["tokens_per_sec"] for item in run_results) / max(len(run_results), 1),
                2,
            ),
            "avg_llm_rounds": round(
                sum(item["llm_rounds"] for item in run_results) / max(len(run_results), 1),
                2,
            ),
            "avg_tool_calls": round(
                sum(item["tool_calls"] for item in run_results) / max(len(run_results), 1),
                2,
            ),
        },
    }

    out_json = results_dir / f"{result_profile}.json"
    out_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {out_json}")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run OpenClaw benchmark tasks")
    parser.add_argument(
        "--config",
        required=True,
        type=Path,
        help="Model profile YAML (e.g. configs/llamacpp_gguf_q4.yaml, configs/openai_baseline.yaml)",
    )
    parser.add_argument(
        "--tasks-dir",
        type=Path,
        default=ROOT / "benchmarks" / "tasks",
        help="Directory with task YAML files",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=ROOT / "benchmarks" / "results",
        help="Output directory for JSON results",
    )
    parser.add_argument(
        "--workspaces-dir",
        type=Path,
        default=None,
        help=(
            "Directory to persist per-task workspaces. By default, tasks are "
            "written under .openclaw/<profile>/workspace/<task_id>."
        ),
    )
    parser.add_argument(
        "--ephemeral-workspaces",
        action="store_true",
        help="Use temporary workspaces and delete them after each task",
    )
    parser.add_argument("--task-id", default="", help="Run only one task id")
    parser.add_argument(
        "--skip-setup",
        action="store_true",
        help="Skip llama.cpp/OpenClaw startup and use existing services/state",
    )
    parser.add_argument(
        "--agent-mode",
        choices=sorted(VALID_AGENT_MODES),
        default=None,
        help="Benchmark agent mode: single (default main agent) or multi (coordinator + roles)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.config.is_file():
        print(f"Config not found: {args.config}", file=sys.stderr)
        return 1
    try:
        run_profile(
            args.config,
            args.tasks_dir,
            args.results_dir,
            agent_mode=resolve_agent_mode(load_yaml(args.config), args.agent_mode),
            workspaces_dir=args.workspaces_dir,
            ephemeral_workspaces=args.ephemeral_workspaces,
            task_id_filter=args.task_id or None,
            skip_setup=args.skip_setup,
        )
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
