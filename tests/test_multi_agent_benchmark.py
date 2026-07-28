from __future__ import annotations

import json
import sys
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from build_openclaw_config import (  # noqa: E402
    BENCHMARK_HARNESS_META_FILE,
    MULTI_AGENT_IDS,
    agent_container_paths,
    apply_agent_mode,
    benchmark_harness_meta_path,
    build_openclaw_config,
    multi_agent_tool_policy,
    normalize_agent_mode,
)
from run_openclaw_benchmark import (  # noqa: E402
    BENCHMARK_ACTIVE_TASK_FILE,
    build_coordinator_message,
    build_result_profile,
    normalize_openclaw_response,
    parse_openclaw_response,
    prepare_multi_agent_task_links,
    prepare_workspace,
    read_installed_agent_mode,
    resolve_agent_mode,
    resolve_entry_agent_id,
    run_openclaw_task,
    transcript_indicates_verifier_pass,
    validate_installed_agent_mode,
    write_benchmark_active_task,
)
import run_openclaw_benchmark as benchmark_runner  # noqa: E402
from utils.files import load_yaml  # noqa: E402


@pytest.fixture
def local_cfg() -> dict:
    return load_yaml(ROOT / "configs" / "llamacpp_gguf_q8.yaml")


def test_normalize_agent_mode_rejects_unknown() -> None:
    with pytest.raises(ValueError, match="Invalid agent_mode"):
        normalize_agent_mode("hybrid")


def test_resolve_agent_mode_cli_overrides_yaml(local_cfg: dict) -> None:
    local_cfg["openclaw"] = {"agent_mode": "single"}
    assert resolve_agent_mode(local_cfg, "multi") == "multi"


def test_resolve_entry_agent_id() -> None:
    assert resolve_entry_agent_id("single") == "main"
    assert resolve_entry_agent_id("multi") == "coordinator"


def test_multi_agent_paths_are_unique() -> None:
    paths = [agent_container_paths(agent_id) for agent_id in MULTI_AGENT_IDS]
    workspaces = {item["workspace"] for item in paths}
    agent_dirs = {item["agentDir"] for item in paths}
    assert len(workspaces) == len(MULTI_AGENT_IDS)
    assert len(agent_dirs) == len(MULTI_AGENT_IDS)


def test_multi_agent_tool_policies(local_cfg: dict, tmp_path: Path) -> None:
    config: dict = {"agents": {"defaults": {"workspace": "/workspace"}}}
    apply_agent_mode(
        config,
        agent_mode="multi",
        model_ref="local/qwen3.5-0.8b",
        skills=[],
    )

    assert config["tools"]["agentToAgent"]["enabled"] is True
    assert config["tools"]["agentToAgent"]["allow"] == list(MULTI_AGENT_IDS)
    assert "benchmark" not in config

    by_id = {entry["id"]: entry for entry in config["agents"]["list"]}
    assert set(by_id) == set(MULTI_AGENT_IDS)
    assert by_id["coordinator"]["default"] is True
    assert by_id["coordinator"]["model"] == "local/qwen3.5-0.8b"
    assert "timeoutSeconds" not in by_id["planner"]
    assert "skipBootstrap" not in by_id["coder"]
    assert "benchmark_verify" in multi_agent_tool_policy("verifier")["allow"]
    assert "benchmark_verify" in multi_agent_tool_policy("coder")["deny"]
    assert "sessions_send" in multi_agent_tool_policy("coordinator")["allow"]
    assert "write" in multi_agent_tool_policy("planner")["deny"]

    out = build_openclaw_config(local_cfg, tmp_path, agent_mode="multi")
    installed = json.loads(out.read_text(encoding="utf-8"))
    assert "benchmark" not in installed
    assert len(installed["agents"]["list"]) == 4
    meta = json.loads(benchmark_harness_meta_path(tmp_path).read_text(encoding="utf-8"))
    assert meta["agent_mode"] == "multi"
    assert BENCHMARK_HARNESS_META_FILE == "benchmark-harness.json"


def test_build_result_profile_includes_mode(tmp_path: Path) -> None:
    task_file = tmp_path / "simple_hello.yaml"
    task_file.write_text(
        "id: simple_hello\ncomplexity: simple\nprompt: hello\nsuccess_checks: []\n",
        encoding="utf-8",
    )
    profile, description = build_result_profile(
        ROOT / "configs" / "openai_baseline.yaml",
        [task_file],
        "multi",
    )
    assert profile == "openai_baseline__multi__simple_hello__simple"
    assert "[multi]" in description


def test_prepare_workspace_multi_task_instructions(tmp_path: Path) -> None:
    task = {
        "id": "simple_hello",
        "complexity": "simple",
        "prompt": "Create hello.py",
        "success_checks": [],
    }
    prepare_workspace(tmp_path, task, agent_mode="multi")
    task_md = (tmp_path / "TASK.md").read_text(encoding="utf-8")
    assert "coordinator will delegate" in task_md
    assert "benchmark_verify once" not in task_md


def test_build_coordinator_message(tmp_path: Path) -> None:
    (tmp_path / "TASK.md").write_text("Do the thing.", encoding="utf-8")
    message = build_coordinator_message(
        tmp_path,
        container_workspace=PurePosixPath("/workspace/task"),
    )
    assert "Do the thing." in message
    assert "sessions_send" in message
    assert "/workspace/task" in message
    assert "/workspace/task/TASK_CHECKS.json" in message
    assert "`task/file.py`" in message
    assert 'benchmark_verify({ checks_path: "/workspace/task/TASK_CHECKS.json" })' in message


def test_prepare_multi_agent_task_links(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    workspace = state_dir / "workspace" / "simple_hello"
    workspace.mkdir(parents=True)
    (workspace / "TASK.md").write_text("hello", encoding="utf-8")

    prepare_multi_agent_task_links(
        state_dir,
        workspace,
        task_id="simple_hello",
        container_workspace=PurePosixPath("/workspace/simple_hello"),
    )

    active_task = json.loads(
        (state_dir / "workspace" / BENCHMARK_ACTIVE_TASK_FILE).read_text(encoding="utf-8")
    )
    assert active_task["task_id"] == "simple_hello"
    assert active_task["checks_path"] == "/workspace/simple_hello/TASK_CHECKS.json"

    for role in ("planner", "coder", "verifier"):
        link = state_dir / f"workspace-{role}" / "simple_hello"
        assert link.is_symlink()
        assert link.resolve() == workspace.resolve()


def test_write_benchmark_active_task(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    path = write_benchmark_active_task(
        state_dir,
        task_id="openai_human_eval_0",
        container_workspace=PurePosixPath("/workspace/openai_human_eval_0"),
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["task_path"] == "/workspace/openai_human_eval_0"
    assert payload["checks_path"] == "/workspace/openai_human_eval_0/TASK_CHECKS.json"


def test_normalize_openclaw_response_unwraps_gateway_result() -> None:
    wrapped = {
        "result": {
            "payloads": [{"text": "done"}],
            "meta": {"toolSummary": {"calls": 2, "tools": ["read"]}},
        }
    }
    normalized = normalize_openclaw_response(wrapped)
    assert normalized["payloads"] == [{"text": "done"}]
    assert normalized["meta"]["toolSummary"]["calls"] == 2


def test_parse_openclaw_response_unwraps_gateway_json() -> None:
    stdout = json.dumps(
        {
            "result": {
                "payloads": [{"text": "ALL BENCHMARK CHECKS PASSED"}],
                "meta": {"durationMs": 1500},
            }
        }
    )
    parsed = parse_openclaw_response(stdout)
    assert parsed is not None
    assert parsed["payloads"][0]["text"] == "ALL BENCHMARK CHECKS PASSED"
    assert parsed["meta"]["durationMs"] == 1500


def test_transcript_indicates_verifier_pass() -> None:
    transcript = [{"role": "assistant", "content": "ALL BENCHMARK CHECKS PASSED. STOP NOW."}]
    assert transcript_indicates_verifier_pass(transcript) is True
    assert transcript_indicates_verifier_pass([], "All checks passed.") is True
    assert transcript_indicates_verifier_pass([], "still working") is False


def test_multi_agent_runner_joins_gateway_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_dir = tmp_path / "state"
    workspace = state_dir / "workspace" / "task"
    workspace.mkdir(parents=True)
    (workspace / "TASK.md").write_text("Do the thing.", encoding="utf-8")
    (state_dir / "openclaw.json").write_text(
        json.dumps({"gateway": {"auth": {"token": "test-gateway-token"}}}),
        encoding="utf-8",
    )
    captured: dict[str, list[str]] = {}

    monkeypatch.setattr(benchmark_runner, "ensure_openclaw_image", lambda: None)
    monkeypatch.setattr(
        benchmark_runner,
        "resolve_gateway_container_id",
        lambda: "gateway-container-id",
    )

    def fake_run(command: list[str], **_: object) -> SimpleNamespace:
        captured["command"] = command
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(benchmark_runner.subprocess, "run", fake_run)

    run_openclaw_task(
        workspace=workspace,
        state_dir=state_dir,
        cfg={"agent": {"timeout_seconds": 10}},
        task_id="task",
        profile="test",
        agent_mode="multi",
        agent_id="coordinator",
        message="Coordinate the task.",
    )

    command = captured["command"]
    assert command[command.index("--network") + 1] == "container:gateway-container-id"
    assert "OPENCLAW_GATEWAY_URL=ws://127.0.0.1:18789" in command
    assert "OPENCLAW_GATEWAY_TOKEN=test-gateway-token" in command
    assert "OPENCLAW_ALLOW_INSECURE_PRIVATE_WS=1" not in command
    assert "--add-host" not in command
    assert "--local" not in command
    assert f"{state_dir / 'workspace'}:/workspace" in command


def test_validate_installed_agent_mode_mismatch(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    benchmark_harness_meta_path(state_dir).write_text(
        json.dumps({"agent_mode": "single"}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="agent_mode='single'"):
        validate_installed_agent_mode(state_dir, "multi")


def test_read_installed_agent_mode_defaults_single(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    assert read_installed_agent_mode(state_dir) == "single"
