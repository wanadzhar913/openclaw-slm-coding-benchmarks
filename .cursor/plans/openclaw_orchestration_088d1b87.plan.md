---
name: openclaw orchestration
overview: Add a Python orchestrator under `src/` that accepts a model/profile config, starts llama.cpp only for local profiles, starts the OpenClaw gateway with the matching OpenClaw config, then runs benchmark tasks and writes JSON results.
todos:
  - id: create-src-cli
    content: Create `src/run_openclaw_benchmark.py` with CLI parsing, config loading, dotenv loading, provider detection, and profile resolution.
    status: completed
  - id: orchestrate-services
    content: Add Docker checks, local llama.cpp health probing/startup, and OpenClaw gateway startup using the existing scripts and matching JSON configs.
    status: completed
  - id: run-tasks
    content: Add task workspace preparation, OpenClaw task execution, success checks, metrics extraction, and results JSON writing.
    status: completed
  - id: verify
    content: Run py_compile, ruff, lints, and a narrow smoke test if local prerequisites are available.
    status: completed
  - id: persist-task-workspaces
    content: Add persistent benchmark task workspaces, including a result field that records where each task workspace was written.
    status: pending
  - id: parse-openclaw-metrics
    content: Parse OpenClaw response metadata into structured result fields such as tool calls, tool failures, execution trace, and final assistant text.
    status: pending
isProject: false
---

# OpenClaw Orchestration Plan

## Approach

Add a new Python CLI under [`src/`](src/) rather than replacing the existing shell scripts. The CLI will reuse [`scripts/start_llama_cpp_server.sh`](scripts/start_llama_cpp_server.sh), [`scripts/setup_openclaw_agent.sh`](scripts/setup_openclaw_agent.sh), and the current config files so behavior stays consistent with the README.

The main command will look like:

```bash
uv run src/run_openclaw_benchmark.py --config configs/llamacpp_gguf_q4.yaml
uv run src/run_openclaw_benchmark.py --config configs/openai_baseline.yaml --task-id simple_hello
```

## Implementation Details

Create [`src/run_openclaw_benchmark.py`](src/run_openclaw_benchmark.py) with these responsibilities:

- Load the selected YAML config, derive the profile name from `name`, and detect OpenAI via `model.provider == "openai"`.
- For non-OpenAI configs, validate the GGUF file path and probe `http://127.0.0.1:<port>/v1/models`; if unreachable, launch [`scripts/start_llama_cpp_server.sh`](scripts/start_llama_cpp_server.sh) with the selected config and wait until it is healthy.
- Start OpenClaw with [`scripts/setup_openclaw_agent.sh`](scripts/setup_openclaw_agent.sh), passing:
  - `openai` plus [`configs/openclaw.openai.json`](configs/openclaw.openai.json) for OpenAI profiles.
  - the local YAML profile name plus [`configs/openclaw.llamacpp.json`](configs/openclaw.llamacpp.json) for llama.cpp profiles.
- Prepare an isolated temporary workspace per benchmark task using [`benchmarks/tasks`](benchmarks/tasks), writing `TASK.md`, `AGENTS.md`, and any task setup files.
- Run the OpenClaw Docker agent against each task, parse JSON output when available, run `success_checks`, and save a results summary to [`benchmarks/results`](benchmarks/results).

## Follow-Up Result Improvements

Update [`src/run_openclaw_benchmark.py`](src/run_openclaw_benchmark.py) so result artifacts are easier to inspect:

- Persist task workspaces under a stable directory such as [`benchmarks/workspaces`](benchmarks/workspaces), or add a `--keep-workspaces` / `--workspaces-dir` option so `/workspace` contents survive after the run.
- Add a `workspace_path` field to each task result pointing to the host-side workspace mounted as `/workspace`.
- Extract `toolSummary.calls` into `tool_calls` instead of leaving the dataclass default at `0`.
- Extract related OpenClaw metadata into structured fields, for example `tool_failures`, `tool_names`, `execution_trace`, `stop_reason`, and `final_assistant_text`.
- Keep raw `openclaw_stdout` / `openclaw_stderr` as diagnostics, but avoid relying on truncated stdout for primary benchmark metrics.

## Verification

After implementation, run read-only-safe validation first with syntax and lint checks:

```bash
uv run python -m py_compile src/run_openclaw_benchmark.py
uv run ruff check src/run_openclaw_benchmark.py
```

Then, if Docker/model prerequisites are available, smoke test one profile/task:

```bash
uv run src/run_openclaw_benchmark.py --config configs/openai_baseline.yaml --task-id simple_hello
```

For local llama.cpp, use:

```bash
uv run src/run_openclaw_benchmark.py --config configs/llamacpp_gguf_q4.yaml --task-id simple_hello
```