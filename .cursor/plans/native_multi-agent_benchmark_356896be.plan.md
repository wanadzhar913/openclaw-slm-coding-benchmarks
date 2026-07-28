---
name: Native Multi-Agent Benchmark
overview: Add a backward-compatible `--agent-mode single|multi` benchmark option. Multi mode will launch a coordinator that delegates through OpenClaw `sessions_send` to three full, isolated configured agents—planner, coder, and verifier—while all roles operate on the same mounted task workspace.
todos:
  - id: configure-native-agents
    content: Generate isolated coordinator/planner/coder/verifier OpenClaw agents and role workspaces
    status: completed
  - id: implement-coordinator-mode
    content: Add CLI mode selection, coordinator delegation workflow, and compatible result metadata
    status: completed
  - id: test-multi-agent
    content: Add unit coverage and run lint/tests plus available smoke tests
    status: completed
  - id: document-workflow
    content: Document multi-agent usage and update the write-up accurately
    status: completed
isProject: false
---

# Native OpenClaw Multi-Agent Benchmark

## Configuration and role isolation
- Extend [`scripts/build_openclaw_config.py`](scripts/build_openclaw_config.py) and [`scripts/setup_openclaw_agent.sh`](scripts/setup_openclaw_agent.sh) to accept the selected mode.
- Preserve the current implicit `main` configuration for `single` mode.
- For `multi` mode, generate OpenClaw-native `agents.list` entries for `coordinator`, `planner`, `coder`, and `verifier`, each with a unique workspace and `agentDir`. Enable `tools.agentToAgent` only for the coordinator-to-role allowlist; channel `bindings` are unnecessary for local CLI benchmark runs.
- Give each role a least-privilege tool policy: coordinator gets session orchestration only, planner is read-only, coder gets coding/shell tools, and verifier gets read/shell plus `benchmark_verify` but no editing tools.

## Coordinator workflow
- Add [`configs/AGENTS.coordinator.md`](configs/AGENTS.coordinator.md) and [`configs/AGENTS.verifier.md`](configs/AGENTS.verifier.md); refine the existing [`configs/AGENTS.planner.md`](configs/AGENTS.planner.md) and [`configs/AGENTS.coder.md`](configs/AGENTS.coder.md) only where needed.
- Have setup populate each agent’s distinct persona workspace. The task project remains mounted once at `/workspace`, which all role prompts access explicitly, avoiding duplicated code while keeping persona and session state isolated.
- Encode the workflow in the coordinator prompt: synchronously call planner, pass its response to coder, call verifier, and on verification failure pass the exact failure back to coder before retrying verifier with a small bounded retry limit. Planner/coder/verifier remain full OpenClaw agents, not tools or spawned subagents.

## Runner and result contract
- Add `--agent-mode {single,multi}` (default `single`) in [`src/run_openclaw_benchmark.py`](src/run_openclaw_benchmark.py), thread it through setup, and invoke `main` or `coordinator` accordingly.
- Keep one top-level OpenClaw invocation in multi mode; the coordinator performs delegation with `sessions_send`. Preserve existing task checks and aggregate fields, while adding `agent_mode`, selected entry-agent metadata, and mode-qualified result filenames so single- and multi-agent results cannot overwrite each other.
- Keep timeouts bounded and ensure `--skip-setup` rejects stale state whose configured mode does not match the requested mode.

## Verification and documentation
- Add focused pytest coverage for generated native agent entries, unique `agentDir`/workspace paths, tool restrictions, mode selection, role prompt installation, stale-state validation, and mode-qualified result naming. Existing live model/API tests remain unchanged.
- Update [`README.md`](README.md) with CLI examples and the coordinator data flow. Update [`WRITEUP.md`](WRITEUP.md) to describe the implemented architecture without claiming benchmark improvements until comparative runs exist.
- Run `uv run ruff` and `uv run pytest`; if Docker/OpenClaw is available, perform one single-mode regression smoke test and one multi-mode task smoke test.