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
from pathlib import Path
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

ROOT = Path(__file__).resolve().parents[1]
OPENCLAW_IMAGE = os.environ.get("OPENCLAW_IMAGE", "openclaw-benchmark:2026.6.9")
OPENCLAW_ENSURE_IMAGE_SCRIPT = ROOT / "scripts" / "ensure_openclaw_image.sh"
AGENTS_TEMPLATE = ROOT / "configs" / "AGENTS.md"
TOOLS_TEMPLATE = ROOT / "configs" / "TOOLS.md"
LLAMA_START_SCRIPT = ROOT / "scripts" / "start_llama_cpp_server.sh"
OPENCLAW_SETUP_SCRIPT = ROOT / "scripts" / "setup_openclaw_agent.sh"
MAX_AGENT_TIMEOUT_SECONDS = 300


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
    skip_setup: bool = False,
) -> Path:
    profile = resolve_profile(cfg)
    config_path = config_path.resolve()
    state_dir = state_dir_for_profile(profile)

    if skip_setup:
        if not (state_dir / "openclaw.json").is_file():
            raise RuntimeError(
                f"OpenClaw state not found at {state_dir}. "
                f"Run without --skip-setup or execute: bash scripts/setup_openclaw_agent.sh {profile} {config_path}"
            )
        print(f"Skipping OpenClaw setup; using existing state at {state_dir}")
        return state_dir

    if not OPENCLAW_SETUP_SCRIPT.is_file():
        raise RuntimeError(f"Missing setup script: {OPENCLAW_SETUP_SCRIPT}")
    if not config_path.is_file():
        raise RuntimeError(f"Missing benchmark config: {config_path}")

    print(f"Starting OpenClaw gateway (profile={profile}, config={config_path.name})...")
    subprocess.run(
        ["bash", str(OPENCLAW_SETUP_SCRIPT), profile, str(config_path)],
        check=True,
        cwd=ROOT,
    )
    if not (state_dir / "openclaw.json").is_file():
        raise RuntimeError(f"OpenClaw setup completed but config was not written to {state_dir}")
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


def prepare_workspace(workspace: Path, task: dict[str, Any], agent_cfg: dict[str, Any] | None = None) -> None:
    workspace.mkdir(parents=True, exist_ok=True)

    agents_md = AGENTS_TEMPLATE.read_text(encoding="utf-8") if AGENTS_TEMPLATE.exists() else ""
    extra = (agent_cfg or {}).get("system_prompt")
    if extra:
        agents_md = agents_md.strip() + "\n\n## Profile Instructions\n\n" + str(extra).strip() + "\n"
    (workspace / "AGENTS.md").write_text(agents_md, encoding="utf-8")

    if TOOLS_TEMPLATE.exists():
        shutil.copy2(TOOLS_TEMPLATE, workspace / "TOOLS.md")

    complexity = str(task.get("complexity", "unknown")).lower()
    task_prompt = str(task["prompt"]).strip()
    task_prompt = (
        f"Task complexity: {complexity}\n\n"
        f"{task_prompt}\n\n"
        "Benchmark harness instruction:\n"
        "First complete the task exactly as requested. Do not run verification before "
        "making the required changes. After the task-specific verification command "
        "succeeds, call benchmark_verify once. If benchmark_verify reports all checks "
        "passed, stop immediately with a concise final summary.\n"
    )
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


def extract_usage(response: dict[str, Any]) -> tuple[int, int, int]:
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


def _usage_has_tokens(usage: dict[str, Any]) -> bool:
    for key in (
        "input",
        "output",
        "cacheRead",
        "cacheWrite",
        "total",
        "prompt_tokens",
        "completion_tokens",
        "input_tokens",
        "output_tokens",
        "promptTokens",
        "completionTokens",
        "totalTokens",
    ):
        value = usage.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return True
    return False


def _normalized_output_tokens(usage: dict[str, Any]) -> int:
    for key in ("output", "completion_tokens", "output_tokens", "completionTokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
    return 0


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
        return json.loads(stdout)
    except json.JSONDecodeError:
        for line in reversed(stdout.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
    return None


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
    session_key = f"bench-{profile}-{task_id}"

    if is_openai_profile(cfg):
        api_key_env = cfg["model"].get("api_key_env", "OPENAI_API_KEY")
        if not os.environ.get(api_key_env):
            raise RuntimeError(f"Missing {api_key_env}; add it to .env or export it.")

    ensure_openclaw_image()

    docker_cmd = [
        "docker",
        "run",
        "--rm",
        "--add-host",
        "host.docker.internal:host-gateway",
        "-v",
        f"{workspace.resolve()}:/workspace",
        "-v",
        f"{state_dir.resolve()}:/home/node/.openclaw",
    ]
    for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL"):
        if os.environ.get(key):
            docker_cmd.extend(["-e", f"{key}={os.environ[key]}"])

    task_message = (workspace / "TASK.md").read_text(encoding="utf-8").strip()
    if not task_message:
        raise RuntimeError(f"Task message is empty: {workspace / 'TASK.md'}")

    docker_cmd.extend(
        [
            OPENCLAW_IMAGE,
            "node",
            "openclaw.mjs",
            "agent",
            "--local",
            "--agent",
            "main",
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


def build_result_profile(config_path: Path, task_files: list[Path]) -> tuple[str, str]:
    config_stem = safe_result_part(config_path.stem)
    if len(task_files) == 1:
        task = load_yaml(task_files[0])
        task_id = safe_result_part(task.get("id"))
        complexity = safe_result_part(task.get("complexity"))
        result_profile = f"{config_stem}__{task_id}__{complexity}"
        description = f"{config_path.name} / {task.get('id')} ({task.get('complexity', 'unknown')})"
        return result_profile, description

    result_profile = f"{config_stem}__all_tasks"
    description = f"{config_path.name} / all tasks ({len(task_files)} tasks)"
    return result_profile, description


def run_profile(
    config_path: Path,
    tasks_dir: Path,
    results_dir: Path,
    *,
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

    ensure_docker_available()
    llama_proc: subprocess.Popen[str] | None = None
    try:
        llama_proc = ensure_local_model_server(cfg, config_path)
        state_dir = ensure_openclaw_gateway(cfg, config_path, skip_setup=skip_setup)

        task_files = sorted(tasks_dir.glob("*.yaml"), key=task_sort_key)
        if task_id_filter:
            task_files = [path for path in task_files if load_yaml(path)["id"] == task_id_filter]
            if not task_files:
                raise ValueError(f"Task not found: {task_id_filter}")
        result_profile, result_description = build_result_profile(config_path, task_files)
        results_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n=== Profile: {result_profile} (OpenClaw) ===")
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
            prepare_workspace(workspace, task, agent_cfg=cfg.get("agent") or {})

            print(f"  Task: {task_id} ...", flush=True)
            print(f"    workspace={workspace}", flush=True)
            metrics = run_openclaw_task(
                workspace=workspace,
                state_dir=state_dir,
                cfg=cfg,
                task_id=task_id,
                profile=profile,
            )
            success, check_details, checks_total, checks_passed_count = run_checks(
                workspace, task.get("success_checks", [])
            )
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
            task_success = success and metrics.completed and not metrics.timed_out
            entry = {
                "profile": result_profile,
                "model_profile": profile,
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
                f"    time={metrics.wall_time_s}s success={task_success} "
                f"checks={success} timed_out={metrics.timed_out} "
                f"exit={metrics.exit_code} tools={metrics.tool_calls} tps={tps}",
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
