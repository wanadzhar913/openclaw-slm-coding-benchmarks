# 1.0 Benchmarking SLM Coding Agents with OpenClaw 🦞

This repo benchmarks small language model (SLM) coding agents running through [OpenClaw](https://docs.openclaw.ai/) 🦞 against a fixed set of tasks. Local runs use `llama.cpp` to serve `Qwen3.5-0.8B` GGUF models on CPU; an OpenAI `gpt-4o-mini` profile serves as a reference baseline.

The goal is to **measure how serving and runtime settings affect agent outcomes, not just raw inference speed.** Each profile runs the same five tasks, records wall time, token usage, tool calls, LLM rounds, and pass/fail checks, then writes results to [`benchmarks/results/`](benchmarks/results/). 

# 2.0 TLDR 📝

- Here's the [writeup](WRITEUP.md) for findings, methodology and tuning iterations.
- How to run the project: Start with [3.0 Setup](#30-setup) to install dependencies, then [4.0 Run Benchmarks](#40-run-benchmarks) to execute a profile.
- Configuration Files are found [configs/](configs/).
- Scripts for optimization iteration are found [src/run_openclaw_benchmark.py](/src/run_openclaw_benchmark.py).
- Raw performance logs are found [benchmarks/results](benchmarks/results/).
- Analysis notebooks live in [`notebooks/`](notebooks/) and all the resources I used to prep for this endeavour can be found in [`RESOURCES.md`](RESOURCES.md).

## Architecture

All inference and agent runtime path through Docker. The host only runs the Python orchestrator (`uv`) and mounts local config, models, workspaces, and results.

```mermaid
sequenceDiagram
  participant Orch as Orchestrator<br/>run_openclaw_benchmark.py
  participant Llama as llama-cpp-server<br/>:8080
  participant Gateway as openclaw-gateway<br/>:18789
  participant Agent as openclaw agent<br/>ephemeral container
  participant WS as Workspace<br/>.openclaw/profile/
  participant Out as Results JSON

  Note over Orch,Gateway: Setup once per profile
  Orch->>Llama: start_llama_cpp_server.sh<br/>mount models/*.gguf
  Orch->>Gateway: setup_openclaw_agent.sh<br/>compose up + openclaw.json
  Gateway-->>Orch: healthz / readyz OK

  Note over Orch,Out: Per task
  Orch->>WS: prepare TASK.md, AGENTS.md, TOOLS.md
  Orch->>Agent: docker run openclaw agent --local
  Agent->>WS: read / write / exec tools
  Agent->>Llama: LLM calls via host.docker.internal:8080
  Agent->>WS: optional benchmark_verify
  Agent-->>Orch: JSON transcript + metrics
  Orch->>WS: run success_checks
  Orch->>Out: write result JSON
```

| Piece | Where it runs | Role |
|---|---|---|
| Orchestrator | Host (`uv run`) | Starts services, prepares workspaces, launches agents, scores checks, writes JSON |
| `llama-cpp-server` | Container | Serves GGUF models on `:8080`; OpenClaw reaches it via `host.docker.internal` |
| `openclaw-gateway` | Container (compose) | Long-lived gateway + Control UI on `:18789` |
| Agent run | Ephemeral container | Executes one task against `/workspace`, then exits |
| `openclaw-benchmark` image | Custom Dockerfile | `alpine/openclaw:2026.6.9` + `pytest` / `pip` / `uv` for in-container verification |
| OpenAI* | External API | Reference baseline when using the `openai` profile |

**OpenAI profile skips `llama-cpp-server`; the agent calls the OpenAI API instead.*

# 3.0 Setup 🛠️

Ensure Docker is installed on your system as we'll be using it to host vLLM, llama.cpp endpoints and the OpenClaw gateway. For my development setup, I'm on WSL 2 using [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) with:
- Docker version 29.6.1, build 8900f1d
- Docker Compose version v5.3.0
- a beat up MSI Laptop with*:
  - NumberOfLogicalProcessors (threads): 12
  - NumberOfCores (physical units): 8

Next, set up Python dependencies by installing [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv venv
source .venv/bin/activate # WSL 2
# .\.venv\Scripts\activate.bat # Windows CMD

uv sync --group dev
```

**I ran `wmic cpu get NumberOfCores,NumberOfLogicalProcessors` in the CMD to find this*

# 4.0 Run Benchmarks 🏃🏻‍♀️

The recommended entry point is the Python orchestrator at [`src/run_openclaw_benchmark.py`](src/run_openclaw_benchmark.py). It handles:

1. Starting the llama.cpp server for local profiles (if not already running)
2. Starting the OpenClaw Docker gateway with the matching config
3. Running benchmark tasks from [`benchmarks/tasks/`](benchmarks/tasks/)
4. Writing JSON results to [`benchmarks/results/`](benchmarks/results/)
5. Persisting per-task workspaces under `.openclaw/<profile>/workspace/<task_id>/`

To verify agent turns via the OpenClaw UI, you can go to [localhost:18789/<TOKEN_ID>](localhost:18789/). We've hardcoded the token [here](/configs/openclaw.gateway.env) for simplicity.

![openclaw-ui](/assets/openclaw_ui.png)

## 4.1 Model profiles

For llama.cpp profiles, download the GGUF model first if needed:

```bash
bash scripts/download_models.sh q4
```

For the `openai` profile, set `OPENAI_API_KEY` in `.env`.

Below are example profile permutations. Each YAML is a self-contained run config: same model family, different serving knobs.

| Profile | What changes | Profile YAML |
|---|---|---|
| `llamacpp_gguf_q4` | Q4_K_M GGUF | `configs/llamacpp_gguf_q4.yaml` |
| `llamacpp_gguf_q5` | Q5_K_M GGUF | `configs/llamacpp_gguf_q5.yaml` |
| `llamacpp_gguf_q8` | Q8_0 GGUF baseline (`n_batch=512`) | `configs/llamacpp_gguf_q8.yaml` |
| `llamacpp_gguf_q8_nbatch_128` | Q8 + `n_batch=128` | `configs/llamacpp_gguf_q8_nbatch_128.yaml` |
| `llamacpp_gguf_q8_nbatch_1024` | Q8 + `n_batch=1024` (best local) | `configs/llamacpp_gguf_q8_nbatch_1024.yaml` |
| `llamacpp_gguf_q8_nbatch_2048` | Q8 + `n_batch=2048` | `configs/llamacpp_gguf_q8_nbatch_2048.yaml` |
| `llamacpp_gguf_q8_kv_cache_type_q4_0` | Q8 + KV cache `q4_0` | `configs/llamacpp_gguf_q8_kv_cache_type_q4_0.yaml` |
| `llamacpp_gguf_q8_kv_cache_type_q8_0` | Q8 + KV cache `q8_0` | `configs/llamacpp_gguf_q8_kv_cache_type_q8_0.yaml` |
| `openai` | OpenAI `gpt-4o-mini` reference | `configs/openai_baseline.yaml` |

OpenClaw config is generated into `.openclaw/<profile>/openclaw.json` from the profile YAML via [`build_openclaw_config.py`](scripts/build_openclaw_config.py).

The orchestrator and default `setup_openclaw_agent.sh` flow both pass the profile YAML above. The container reads the generated `.openclaw/<profile>/openclaw.json`, not the YAML directly.

Optional override: pass a hand-maintained OpenClaw JSON as the second argument to setup (e.g. [`configs/openclaw.llamacpp.json`](configs/openclaw.llamacpp.json)) to skip the Python builder and use that file as the base instead.

## 4.2 Run with the orchestrator

Ensure your Docker/Docker Desktop is accessible. Run all tasks for a profile:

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
| `--agent-mode` | `single` (default) or `multi` (coordinator delegates to planner/coder/verifier via OpenClaw `sessions_send`) |

### Multi-agent mode

Multi-agent runs use OpenClaw-native isolated agents (`agents.list` with separate `agentDir` and persona workspaces). The harness still mounts one task project at `/workspace`; a **coordinator** agent delegates to **planner**, **coder**, and **verifier** using `sessions_send`.

```bash
# Multi-agent benchmark (same task set, mode-qualified results JSON)
uv run src/run_openclaw_benchmark.py --config configs/openai_baseline.yaml --agent-mode multi

# Single task, multi-agent
uv run src/run_openclaw_benchmark.py --config configs/llamacpp_gguf_q8.yaml --agent-mode multi --task-id simple_hello
```

Setup writes role personas under `.openclaw/<profile>/workspace-<role>/` and records the mode in `.openclaw/<profile>/openclaw.json` (`benchmark.agent_mode`). Results are written as `benchmarks/results/<config_stem>__<mode>__...json` so single- and multi-agent runs do not overwrite each other.

Role prompts live in [`configs/AGENTS.coordinator.md`](configs/AGENTS.coordinator.md), [`configs/AGENTS.planner.md`](configs/AGENTS.planner.md), [`configs/AGENTS.coder.md`](configs/AGENTS.coder.md), and [`configs/AGENTS.verifier.md`](configs/AGENTS.verifier.md).

```mermaid
sequenceDiagram
  participant Orch as Orchestrator
  participant Coord as coordinator agent
  participant Plan as planner agent
  participant Code as coder agent
  participant Ver as verifier agent
  participant WS as /workspace task files

  Orch->>Coord: openclaw agent --agent coordinator
  Coord->>Plan: sessions_send(agentId planner)
  Plan->>WS: read TASK.md / inspect files
  Plan-->>Coord: numbered plan
  Coord->>Code: sessions_send(agentId coder)
  Code->>WS: edit / exec
  Code-->>Coord: implementation summary
  Coord->>Ver: sessions_send(agentId verifier)
  Ver->>WS: exec + benchmark_verify
  Ver-->>Coord: pass/fail
  Coord-->>Orch: final summary
```

## 4.3 Outputs

After a run:

- **Results JSON:** `benchmarks/results/<config_stem>__<agent_mode>__<task_id>__<complexity>.json` for single-task runs
  - Per-task metrics: wall time, token usage, tool calls, success checks, transcript
  - Example: `benchmarks/results/openai_baseline__single__simple_hello__simple.json`
  - Multi-agent example: `benchmarks/results/openai_baseline__multi__all_tasks.json`
  - Full-profile runs use `benchmarks/results/<config_stem>__<agent_mode>__all_tasks.json`
  - Legacy runs without a mode segment may still exist as `<config_stem>__all_tasks.json`
- **Task workspaces:** `.openclaw/<profile>/workspace/<task_id>/`
  - Contains `TASK.md`, `AGENTS.md`, `TOOLS.md`, and any files created by the agent
  - Example: `.openclaw/llamacpp_gguf_q4/workspace/simple_hello/hello.py`

Available benchmark tasks:

- [`simple_hello`](/benchmarks/tasks/simple_hello.yaml)
- [`medium_two_sum`](/benchmarks/tasks/medium_two_sum.yaml)
- [`medium_openai_human_eval_0`](/benchmarks/tasks/medium_openai_human_eval_0.yaml)
- [`medium_openai_human_eval_77`](/benchmarks/tasks/medium_openai_human_eval_77.yaml)
- [`complex_refactor`](/benchmarks/tasks/complex_refactor.yaml)
- [`complex_multifiletest_stock`](/benchmarks/tasks/complex_multifiletest_stock.yaml)

## 4.4 Manual setup (optional)

Use these scripts directly if you want to inspect or debug services outside the orchestrator.

### Start the llama.cpp server

```bash
# Default config
bash scripts/start_llama_cpp_server.sh

# Specific benchmark config
bash scripts/start_llama_cpp_server.sh configs/llamacpp_gguf_q4.yaml

# Stop the server
docker stop llama-cpp-server
docker rm llama-cpp-server
```

See [5.0 Teardown](#50-teardown) for stopping all services together.

### Start OpenClaw

```bash
# llama.cpp + OpenClaw (Q8 example; profile YAML is the default second arg)
bash scripts/start_llama_cpp_server.sh configs/llamacpp_gguf_q8.yaml
bash scripts/setup_openclaw_agent.sh llamacpp_gguf_q8

# OpenAI baseline
bash scripts/setup_openclaw_agent.sh openai configs/openai_baseline.yaml multi
```

Multi-agent setup passes `multi` as the third argument (or set `OPENCLAW_AGENT_MODE=multi`). Single-agent remains the default when omitted.

To use a static OpenClaw JSON template instead of the generated config (see [Optional static OpenClaw JSON templates](#optional-static-openclaw-json-templates)):

```bash
bash scripts/setup_openclaw_agent.sh llamacpp_gguf_q8 configs/openclaw.llamacpp.json
bash scripts/setup_openclaw_agent.sh openai configs/openclaw.openai.json
```

Setup writes config and state under `.openclaw/<profile>/`, mounts `.openclaw/<profile>/workspace` as `/workspace` in the container, and for single-agent local profiles copies `configs/AGENTS.md` and `configs/TOOLS.md` into the profile workspace. Multi-agent setup also installs role personas under `.openclaw/<profile>/workspace-<role>/`. On success, the script prints the Control UI dashboard URL (with token) and WebSocket endpoint.

Reprint the dashboard URL and token later:

```bash
bash scripts/print_openclaw_gateway_token.sh llamacpp_gguf_q8
```

See [5.0 Teardown](#50-teardown) to stop OpenClaw, llama.cpp, or vLLM when you are done.

### Start the vLLM server

```bash
lscpu -e
```

Then run:

```bash
bash scripts/start_vllm_cpu_server.sh configs/vllm_w4a16_autoround_gptq.yaml
```

# 5.0 Teardown 🥲

Stop services when you are finished benchmarking or debugging. The orchestrator stops llama.cpp automatically if it started that server for a run; manually started services need to be stopped yourself.

## Stop OpenClaw gateway

Use the same profile name you passed to `setup_openclaw_agent.sh`:

```bash
# llama.cpp profiles: llamacpp_gguf_q4, llamacpp_gguf_q5, llamacpp_gguf_q8
bash scripts/teardown_openclaw_agent.sh llamacpp_gguf_q4

# OpenAI baseline
bash scripts/teardown_openclaw_agent.sh openai
```

[`scripts/teardown_openclaw_agent.sh`](scripts/teardown_openclaw_agent.sh) runs `docker compose down --remove-orphans` in the local `openclaw/` checkout when compose files are present. If that directory is missing, it falls back to stopping and removing any running containers whose names match `openclaw-*`.

This stops the gateway stack only. It does not remove `.openclaw/<profile>/` state on the host.

## Stop llama.cpp server

If you started llama.cpp manually (or left it running after `--skip-setup`):

```bash
docker stop llama-cpp-server
docker rm llama-cpp-server
```

Or in one step:

```bash
docker rm -f llama-cpp-server
```

The container name defaults to `llama-cpp-server` (`LLAMA_CPP_CONTAINER_NAME` overrides it in `start_llama_cpp_server.sh`).

## Stop vLLM server

If you started a vLLM CPU server:

```bash
docker stop vllm-cpu-server
docker rm vllm-cpu-server
```

Or:

```bash
docker rm -f vllm-cpu-server
```

The container name defaults to `vllm-cpu-server` (`VLLM_CONTAINER_NAME` overrides it in `start_vllm_cpu_server.sh`).
