# 0.0 Introduction

# 1.0 Setup

Ensure Docker is installed on your system as we'll be using it to host vLLM, llama.cpp endpoints and the OpenClaw gateway. For my development setup, I'm using [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) with:
- Docker version 29.6.1, build 8900f1d
- Docker Compose version v5.3.0

Next, set up Python dependencies by installing [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv venv

source .venv/bin/activate # WSL
# .\.venv\Scripts\activate.bat # Windows CMD

uv sync --group dev
```

# 3.0 Run Benchmarks

## 3.1 Prerequisites

### Start the llama.cpp server

```bash
# Default config
bash scripts/start_llama_cpp_server.sh

# Specific benchmark config
bash scripts/start_llama_cpp_server.sh configs/iter1_gguf_q4.yaml

# docker stop
docker stop llama-cpp-server
```

### Start the vLLM server

```bash
lscpu -e # 
```

Then alter

``` bash
bash scripts/start_vllm_cpu_server.sh configs/vllm_w4a16_autoround_gptq.yaml
```

### Start OpenClaw

OpenClaw runs as a Docker gateway. Use `scripts/setup_openclaw_agent.sh` with a profile:

| Profile | Model backend | Config |
|---|---|---|
| `llamacpp_gguf_q4` | llama.cpp (Q4) | `configs/llamacpp_gguf_q4.yaml` |
| `llamacpp_gguf_q5` | llama.cpp (Q5) | `configs/llamacpp_gguf_q5.yaml` |
| `llamacpp_gguf_q8` | llama.cpp (Q8) | `configs/llamacpp_gguf_q8.yaml` |
| `openai` | OpenAI API | `configs/openai_baseline.yaml` |

For llama.cpp profiles, start the llama.cpp server first (see above). For the `openai` profile, set `OPENAI_API_KEY` in `.env`.

```bash
# llama.cpp + OpenClaw (Q8 example)
bash scripts/start_llama_cpp_server.sh configs/llamacpp_gguf_q8.yaml
bash scripts/setup_openclaw_agent.sh llamacpp_gguf_q8

# OpenAI baseline
bash scripts/setup_openclaw_agent.sh openai

# Optional: override the default config for a profile
bash scripts/setup_openclaw_agent.sh llamacpp_gguf_q8 configs/llamacpp_gguf_q8.yaml
```

Setup writes config and state under `.openclaw/<profile>/`, mounts `.openclaw/<profile>/workspace` as `/workspace` in the container, and for non-OpenAI profiles copies `configs/AGENTS.md` and `configs/TOOLS.md` into the workspace. On success, the script prints the Control UI dashboard URL (with token) and WebSocket endpoint.

Reprint the dashboard URL and token later:

```bash
bash scripts/print_openclaw_gateway_token.sh llamacpp_gguf_q8
```

Stop the gateway:

```bash
bash scripts/teardown_openclaw_agent.sh llamacpp_gguf_q8
```




# 7.0 Resources

## Configuring OpenClaw
- [OpenClaw 🦞 Docker 🐳 install](https://docs.openclaw.ai/install/docker#manual-flow)
- [OpenClaw 🦞 Hosting configurations with local models](https://docs.openclaw.ai/install/docker#host-local-providers)
- [OpenClaw: Complete Setup & Optimization Guide I Wish I had](https://github.com/ishwarjha/openclaw-setup-guide-i-wish-i-had)
- [Sandboxing Configurations](https://docs.openclaw.ai/gateway/sandboxing/#modes)

## Serving Engines
- [vLLM [CPU]](https://docs.vllm.ai/en/stable/getting_started/installation/cpu/#pre-built-images)
- [How to Run vLLM on CPU - Full Setup Guide](https://youtu.be/szB1efupeFQ?si=vKwDwf2VBS7WkAbF)
- [](https://docs.vllm.ai/en/stable/getting_started/installation/cpu/#which-dtype-should-be-used)
- [llama.cpp Docker setup guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md)

## Datasets
- [openai/openai_humaneval](https://huggingface.co/datasets/openai/openai_humaneval) - This handwritten dataset includes 164 Python programming problems with a function sig- nature, docstring, body, and several unit tests.
- For multi-file, unit test generation coding tasks, we took a sample question from the [MultiFileTest paper](https://arxiv.org/html/2502.06556v5) based on Scenario 1: Vanilla Unit Test Generation (Section 3: Unit Test Generation). We chose the Python [stock](https://github.com/YiboWANG214/ProjectTest/tree/main/dataset/Python/stock) problem due to it being relatively short. We also use adapt their [prompt](https://github.com/YiboWANG214/ProjectTest/blob/main/ProjectTest/Python/original_prompt.json#L115). Much like the paper, here we will benchmark on Execution Rate (the percentage of projects in which the generated test suites compile/execute successfully) and Coverage Rate. However, we leave out Correctness Rate due to complexity.
- **Special mention:** [SWE-bench Datasets](https://www.swebench.com/SWE-bench/guides/datasets/) - SWE-bench offers multiple datasets for evaluating language models on software engineering tasks. We initially wanted to use a sample task from [SWE-bench/SWE-bench](https://huggingface.co/datasets/SWE-bench/SWE-bench) on 🤗 (which is their full benchamrk from diverse repositories) but decided that it would be too complex as we'd have to download the specific repository (and commit hash) to our machine.

## Miscellaneous
- [Production-grade engineering skills for AI coding agents @ addyosmani](https://github.com/addyosmani/agent-skills/tree/main)
- [PyTest skill from Microsoft's debugpy](https://github.com/microsoft/debugpy/blob/main/.claude/skills/pytest/SKILL.md)
- [A curated list of awesome MDC files for Cursor projects.](https://github.com/benallfree/awesome-mdc/tree/main/rules)