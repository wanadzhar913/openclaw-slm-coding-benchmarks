# 0.0 Introduction

# 1.0 Setup

Ensure Docker is installed on your system as we'll be using it to host vLLM, llama.cpp endpoints and the OpenClaw gateway. For my development setup, I'm on WSL2 using [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) with:
- Docker version 29.6.1, build 8900f1d
- Docker Compose version v5.3.0

Next, set up Python dependencies by installing [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv venv
source .venv/bin/activate # WSL2
# .\.venv\Scripts\activate.bat # Windows CMD

uv sync --group dev
```

# 3.0 Run Benchmarks

The recommended entry point is the Python orchestrator at [`src/run_openclaw_benchmark.py`](src/run_openclaw_benchmark.py). It handles:

1. Starting the llama.cpp server for local profiles (if not already running)
2. Starting the OpenClaw Docker gateway with the matching config
3. Running benchmark tasks from [`benchmarks/tasks/`](benchmarks/tasks/)
4. Writing JSON results to [`benchmarks/results/`](benchmarks/results/)
5. Persisting per-task workspaces under `.openclaw/<profile>/workspace/<task_id>/`

## 3.1 Model profiles

| Profile | Model backend | Config YAML | OpenClaw config |
|---|---|---|---|
| `llamacpp_gguf_q4` | llama.cpp (Q4) | `configs/llamacpp_gguf_q4.yaml` | `configs/openclaw.llamacpp.json` |
| `llamacpp_gguf_q5` | llama.cpp (Q5) | `configs/llamacpp_gguf_q5.yaml` | `configs/openclaw.llamacpp.json` |
| `llamacpp_gguf_q8` | llama.cpp (Q8) | `configs/llamacpp_gguf_q8.yaml` | `configs/openclaw.llamacpp.json` |
| `openai` | OpenAI API | `configs/openai_baseline.yaml` | generated from YAML via `build_openclaw_config.py` |

For llama.cpp profiles, download the GGUF model first if needed:

```bash
bash scripts/download_models.sh q4
```

For the `openai` profile, set `OPENAI_API_KEY` in `.env`.

## 3.2 Run with the orchestrator

Run all tasks for a profile:

```bash
# Local llama.cpp (Q4 example)
uv run src/run_openclaw_benchmark.py --config configs/llamacpp_gguf_q4.yaml

# OpenAI baseline
uv run src/run_openclaw_benchmark.py --config configs/openai_baseline.yaml
```

Run a single task:

```bash
uv run src/run_openclaw_benchmark.py --config configs/llamacpp_gguf_q4.yaml --task-id simple_hello
```

If llama.cpp and OpenClaw are already running, and you just want to change the `--task-id` (which is the `id` parameter in a [benchmark file](/benchmarks/tasks/simple_hello.yaml)), skip service startup:

```bash
uv run src/run_openclaw_benchmark.py --config configs/llamacpp_gguf_q4.yaml --task-id simple_hello --skip-setup
```

Useful flags:

| Flag | Description |
|---|---|
| `--config` | Model profile YAML (required) |
| `--task-id` | Run only one task from `benchmarks/tasks/` |
| `--tasks-dir` | Override task directory (default: `benchmarks/tasks`) |
| `--results-dir` | Override results directory (default: `benchmarks/results`) |
| `--workspaces-dir` | Override workspace root (default: `.openclaw/<profile>/workspace`) |
| `--ephemeral-workspaces` | Use temporary workspaces and delete them after each task |
| `--skip-setup` | Reuse existing llama.cpp / OpenClaw services and state |

## 3.3 Outputs

After a run:

- **Results JSON:** `benchmarks/results/<config_stem>__<task_id>__<complexity>.json` for single-task runs
  - Per-task metrics: wall time, token usage, tool calls, success checks, transcript
  - Example: `benchmarks/results/llamacpp_gguf_q4__simple_hello__simple.json`
  - Full-profile runs use `benchmarks/results/<config_stem>__all_tasks.json`
- **Task workspaces:** `.openclaw/<profile>/workspace/<task_id>/`
  - Contains `TASK.md`, `AGENTS.md`, `TOOLS.md`, and any files created by the agent
  - Example: `.openclaw/llamacpp_gguf_q4/workspace/simple_hello/hello.py`

Available benchmark tasks:

- `simple_hello`
- `medium_two_sum`
- `medium_openai_human_eval_77`
- `complex_refactor`
- `multifiletest_stock`

## 3.4 Manual setup (optional)

Use these scripts directly if you want to inspect or debug services outside the orchestrator.

### Start the llama.cpp server

```bash
# Default config
bash scripts/start_llama_cpp_server.sh

# Specific benchmark config
bash scripts/start_llama_cpp_server.sh configs/llamacpp_gguf_q4.yaml

# Stop the server
docker stop llama-cpp-server
```

### Start OpenClaw

```bash
# llama.cpp + OpenClaw (Q8 example)
bash scripts/start_llama_cpp_server.sh configs/llamacpp_gguf_q8.yaml
bash scripts/setup_openclaw_agent.sh llamacpp_gguf_q8 configs/openclaw.llamacpp.json

# OpenAI baseline
bash scripts/setup_openclaw_agent.sh openai configs/openai_baseline.yaml
```

Setup writes config and state under `.openclaw/<profile>/`, mounts `.openclaw/<profile>/workspace` as `/workspace` in the container, and for non-OpenAI profiles copies `configs/AGENTS.md` and `configs/TOOLS.md` into the workspace. On success, the script prints the Control UI dashboard URL (with token) and WebSocket endpoint.

Reprint the dashboard URL and token later:

```bash
bash scripts/print_openclaw_gateway_token.sh llamacpp_gguf_q8
```

Stop the gateway:

```bash
# Use the same profile name as setup (llamacpp_gguf_q4, llamacpp_gguf_q5, llamacpp_gguf_q8, or openai)
bash scripts/teardown_openclaw_agent.sh llamacpp_gguf_q4
```

If the local `openclaw/` compose checkout is missing, teardown falls back to stopping any running `openclaw-*` Docker containers directly.

### Start the vLLM server

```bash
lscpu -e
```

Then run:

```bash
bash scripts/start_vllm_cpu_server.sh configs/vllm_w4a16_autoround_gptq.yaml
```
