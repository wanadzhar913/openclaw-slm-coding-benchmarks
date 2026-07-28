- **Written By:** Faiq Adzlan
- **GitHub:** https://github.com/wanadzhar913/2026-intel-senior-genai-swe-assessment

## 1.A Environment Details

The benchmark ran locally on WSL2 with Docker Desktop:

- Docker `29.6.1`, Docker Compose `v5.3.0`
- OpenClaw Docker base image: `alpine/openclaw:2026.6.9`
- Custom OpenClaw image: [`docker/openclaw/Dockerfile`](/docker/openclaw/Dockerfile), adding `pip`, `pytest`, and `uv`
- Python environment managed with `uv`; benchmark entrypoint: [`src/run_openclaw_benchmark.py`](/src/run_openclaw_benchmark.py)
- Local model serving: `llama.cpp` with GGUF files for Q4, Q5, and Q8 variants of `Qwen3.5-0.8B`
- Reference model: `gpt-4o-mini` through the OpenAI API (mainly for testing if the harness and tooling actually worked)

The benchmark harness starts the model server, starts the OpenClaw gateway, runs tasks from [`benchmarks/tasks/`](/benchmarks/tasks/), and writes JSON results to [`benchmarks/results/`](/benchmarks/results/).

## 1.B Difficulties Encountered

### Python Environment

The published `alpine/openclaw` image has Python but not the Python packages needed for benchmark verification. I built a [custom Docker image](/docker/openclaw/Dockerfile) so the agent could run `pytest` and execute verification reliably inside the OpenClaw container.

### vLLM vs llama.cpp

I initially planned to compare `vLLM` and `llama.cpp`. In practice, CPU vLLM was not viable on this laptop: the server repeatedly exhausted local resources, with only 6 physical cores available ([OOM example](/assets/error_docker_vllm_serving_oom_part2.png)). I therefore focused the local experiments on `llama.cpp`, which is the better fit for GGUF models on constrained CPU hardware.

### Agent Harness

The default OpenClaw bootstrap prompt files were too large for the local 0.8B model. I switched the local configs to use `"skipBootstrap": true` and [`"experimental": {"localModelLean": true}`](https://docs.openclaw.ai/concepts/experimental-features#local-model-lean-mode), then supplied a smaller [`AGENTS.md`](/configs/AGENTS.md) and [`TOOLS.md`](/configs/TOOLS.md).

The lean prompt made the task loop more explicit: read `TASK.md`, inspect only relevant files, make minimal edits, verify, call `benchmark_verify`, then stop. I also disabled tool search (`"toolSearch": false`) because the local model often searched for the wrong tool names and get stuck in loops, matching the issue described in [openclaw/openclaw#9912](https://github.com/openclaw/openclaw/issues/9912) (except in this case for failed results).

### Failed PLAN.md Experiment

I tried adding an explicit `PLAN.md` step for task decomposition, but the local agents often interpreted it as a file to read instead of a file to create, wasting a tool call before doing useful work.

![Original PLAN.md prompt experiment](assets/original_agentsmd_with_plan_step.png)

I removed that step and kept the instruction loop in [`AGENTS.md`](/configs/AGENTS.md) simpler.

### Multi-Agent Setup and Workspace Failures

Setting up the multi-agent system was substantially harder than the single-agent harness. OpenClaw gives the coordinator, planner, coder, and verifier separate persona workspaces and session state. However, the benchmark task itself must remain in one shared directory, `.openclaw/<profile>/workspace/<task_id>/`, mounted in the containers as `/workspace/<task_id>/`. Getting those two workspace models to cooperate was the main difficulty.

The first implementation relied too heavily on prompt instructions. Although the coordinator told the coder to use `/workspace/<task_id>/`, the coder's configured workspace was `.openclaw/<profile>/workspace-coder/`. It therefore created files under `workspace-coder/<task_id>/`, while the verifier and host-side checks looked under the shared task workspace. This produced misleading import and missing-file failures even when the generated implementation itself was correct:

```text
Traceback (most recent call last):

File "<string>", line 1, in <module>

ModuleNotFoundError: No module named 'has_close_elements'


FAILED: command_succeeds python3 has_close_elements.py: Command failed: python3 has_close_elements.py

python3: can't open file '/workspace/has_close_elements.py': [Errno 2] No such file or directory

{
  "status": "error",
  "tool": "read",
  "error": "ENOENT: no such file or directory, access '/workspace/simple_hello/hello.py'"
}
```

The root cause had two parts:

1. `benchmark_verify` originally hard-coded both `/workspace/TASK_CHECKS.json` and `cwd=/workspace`. Multi-agent checks actually live at `/workspace/<task_id>/TASK_CHECKS.json`, so imports and commands ran from the wrong directory.
2. Prompting alone did not change the coder's real persona workspace. The coder could still write a valid file into a directory that the verifier never inspected.

What worked was making task placement a harness invariant rather than relying only on the model:

- The harness creates task-specific symlinks in the planner, coder, and verifier persona workspaces. For example, `workspace-coder/simple_hello` points to the shared `workspace/simple_hello` directory.
- The harness writes `/workspace/.benchmark-active-task.json`, which records the active task path and its `TASK_CHECKS.json`.
- `benchmark_verify` now derives its command working directory from the checks file's parent, accepts explicit `workspace` and `checks_path` parameters, and uses the active-task hint as a fallback.
- Every coordinator message repeats the exact task path. The coder is told to write only beneath that path, and the verifier is told to call `benchmark_verify` with `/workspace/<task_id>/TASK_CHECKS.json`.
- The coordinator stops after the first passing verifier response and allows at most one coder/verifier retry, avoiding the repeated success-message loop that previously added several minutes.
- Gateway responses are normalized from `{ "result": { "payloads": ..., "meta": ... } }` before transcript, usage, and completion scoring. This fixed runs where host checks passed but `agent_completed`, tool counts, and `task_success` were reported incorrectly.

The final OpenAI multi-agent run confirms that this arrangement works: `simple_hello` completed in 19.877 seconds, all 4 checks passed, the coordinator exited cleanly with code 0, and the recorded delegation messages contained the correct task and checks paths. The key lesson was that multi-agent reliability required filesystem-level sharing, explicit verification paths, and a strict completion protocol; role prompts alone were not sufficient.

## 2. Baseline Measurements and Methodology

### Tasks (Coding Challenges)

Each profile ran the same 5 benchmark tasks:

- `simple_hello`
- `two_sum`
- `openai_human_eval_77`
- `complex_refactor`
- `multifiletest_stock`

Here's a sample task:

![sample-task](/assets/sample_task.png)

We derive `openai_human_eval_77` from [openai/openai_humaneval](https://huggingface.co/datasets/openai/openai_humaneval). This handwritten dataset includes 164 Python programming problems with a function sig- nature, docstring, body, and several unit tests.

For multi-file, unit test generation coding tasks ala `multifiletest_stock`, we took a sample question from the [MultiFileTest paper](https://arxiv.org/html/2502.06556v5) based on Scenario 1: Vanilla Unit Test Generation (Section 3: Unit Test Generation). We chose the Python [stock](https://github.com/YiboWANG214/ProjectTest/tree/main/dataset/Python/stock) problem due to it being relatively short. We also use adapt their [prompt](https://github.com/YiboWANG214/ProjectTest/blob/main/ProjectTest/Python/original_prompt.json#L115). 

Much like the paper, we benchmarked on Execution Rate (the percentage of projects in which the generated test suites compile/execute successfully) and Coverage Rate (`pytest ... --cov=my_package` set at relatively relaxed 40% in our case). However, we leave out Correctness Rate due to complexity.

### Key Metrics We Track

The key metrics come from `run_profile` in [`src/run_openclaw_benchmark.py`](/src/run_openclaw_benchmark.py), which records one result entry per task and an aggregate summary per profile:

- `task_success`: primary metric; true only when success checks pass, the agent completes, and the run does not time out.
- `check_success_rate`: fraction of task verification checks that passed, useful for partial progress even when the full task fails.
- `agent_timed_out` / `timeout_count`: whether a task exceeded the OpenClaw timeout.
- `wall_time_s`: end-to-end task runtime, aggregated as total and average wall time.
- `tokens_per_sec` / weighted tokens/sec: local serving throughput, computed from completion tokens over wall time.
- `tool_calls` and `tool_failures`: proxy for agent efficiency and tool-use reliability.
- `checks_passed_count == checks_total` but `task_success == false`: cases where benchmark checks passed, but the harness did not mark the run successful because `task_success` also requires the agent to complete cleanly: OpenClaw eixts with code `0`, no errors and avoids timeout (300 seconds).

Full analysis and tables are in [`notebooks/openclaw_results_investigation.ipynb`](/notebooks/openclaw_results_investigation.ipynb).

### Baseline Measurements

We used `llama.cpp` as the local baseline because it supports GGUF directly and ran reliably on the available CPU hardware. The initial local baseline was [`llamacpp_gguf_q8`](/configs/llamacpp_gguf_q8.yaml): Q8 quantization, `n_threads=4`, `n_batch=512`, `n_ctx=131072`, and `max_tokens=4096`.

Baseline local result:

| Profile | Tasks passed | Check pass rate | Timeouts | Wall time | Weighted tok/s |
|---|---:|---:|---:|---:|---:|
| `llamacpp_gguf_q8` | 0/5 | 47.1% | 0 | 388.6s | 10.10 |

This was fast enough to run, but not good enough to complete tasks. It did partially satisfy checks, which made it a useful baseline for tuning.

## 3. Optimization Iterations

### Quantization Sweep

I compared Q4, Q5, and Q8 GGUF profiles to test whether smaller quantization improved speed enough to improve task completion.

| Profile | Tasks passed | Check pass rate | Timeouts | Wall time | Weighted tok/s |
|---|---:|---:|---:|---:|---:|
| `llamacpp_gguf_q4` | 0/5 | 29.4% | 1 | 470.9s | 10.26 |
| `llamacpp_gguf_q5` | 0/5 | 29.4% | 1 | 703.5s | 9.81 |
| `llamacpp_gguf_q8` | 0/5 | 47.1% | 0 | 388.6s | 10.10 |

Q4 and Q5 did not improve task success and reduced check pass rate. The lesson was that smaller quantization was not the limiting factor; the agent needed better runtime behavior and prompt/tool discipline.

### `n_batch` Sweep

Next I tuned `n_batch` while keeping Q8 fixed. **This had the largest impact.**

| Profile | Tasks passed | Check pass rate | Timeouts | Wall time | Weighted tok/s |
|---|---:|---:|---:|---:|---:|
| `llamacpp_gguf_q8_nbatch_128` | 1/5 | 41.2% | 2 | 1036.6s | 5.57 |
| `llamacpp_gguf_q8_nbatch_1024` | 3/5 | 52.9% | 0 | 431.5s | 7.96 |
| `llamacpp_gguf_q8_nbatch_2048` | 0/5 | 41.2% | 1 | 718.8s | 2.84 |

`n_batch=1024` was the best local profile. It completed `simple_hello`, `two_sum`, and `openai_human_eval_77`, with no timeouts. Too small a batch underutilized the server; too large a batch slowed decoding and caused instability.

### KV Cache Quantization

I then tested KV cache quantization to see whether reducing attention-cache memory would improve stability on long-context agent tasks. Since a small local model is more likely to be stressed by long prompts and transcripts, I wanted to test whether [quantizing the KV cache](https://github.com/vllm-project/vllm/issues/4025) helped.

| Profile | Tasks passed | Check pass rate | Timeouts | Wall time | Weighted tok/s |
|---|---:|---:|---:|---:|---:|
| `llamacpp_gguf_q8` | 0/5 | 47.1% | 0 | 388.6s | 10.10 |
| `llamacpp_gguf_q8_kv_cache_type_q4_0` | 0/5 | 47.1% | 2 | 1177.7s | 9.13 |
| `llamacpp_gguf_q8_kv_cache_type_q8_0` | 0/5 | 35.3% | 0 | 693.7s | 9.78 |

KV cache quantization did not help this workload. Q4 KV cache kept the same check pass rate but added timeouts and much higher wall time; Q8 KV cache reduced check pass rate. My interpretation is that memory was not the primary bottleneck after switching to `llama.cpp`; the extra quantization overhead and possible attention-quality loss mattered more than the memory savings for these short, single-agent benchmark runs.

### Reference Baseline

The OpenAI reference using `gpt-4o-mini` passed 4/5 tasks, with `multifiletest_stock` timing out.

| Profile | Tasks passed | Check pass rate | Timeouts | Wall time | Weighted tok/s |
|---|---:|---:|---:|---:|---:|
| `openai` | 4/5 | 88.2% | 1 | 479.1s | 32.47 |

The reference confirms that the harness and tasks are solvable, while also showing that the hardest multi-file task stresses even the stronger hosted baseline.

## 4. Summary

The best local configuration was `llamacpp_gguf_q8_nbatch_1024`, which passed 3/5 tasks. The main negative results were also useful: lower quantization did not improve success, and KV cache quantization increased latency or reduced correctness.

![Agent metrics by profile](/assets/output_agent_metrics_by_model_profile.png)

![Additional agent metrics by profile](/assets/output_agent_metrics_by_model_profile_pt2.png)

![Task outcome by profile](/assets/output_taskoutcome_by_profile.png)

| Profile | Group | Tasks passed | Check pass rate | Timeouts | Wall time | Weighted tok/s | Tool calls | LLM rounds |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `llamacpp_gguf_q4` | Quantization | 0/5 | 29.4% | 1 | 470.9s | 10.26 | 18 | 17 |
| `llamacpp_gguf_q5` | Quantization | 0/5 | 29.4% | 1 | 703.5s | 9.81 | 51 | 56 |
| `llamacpp_gguf_q8` | Local baseline | 0/5 | 47.1% | 0 | 388.6s | 10.10 | 20 | 29 |
| `llamacpp_gguf_q8_nbatch_128` | Batch tuning | 1/5 | 41.2% | 2 | 1036.6s | 5.57 | 28 | 31 |
| `llamacpp_gguf_q8_nbatch_1024` | Batch tuning | 3/5 | 52.9% | 0 | 431.5s | 7.96 | 35 | 41 |
| `llamacpp_gguf_q8_nbatch_2048` | Batch tuning | 0/5 | 41.2% | 1 | 718.8s | 2.84 | 17 | 15 |
| `llamacpp_gguf_q8_kv_cache_type_q4_0` | KV cache | 0/5 | 47.1% | 2 | 1177.7s | 9.13 | 88 | 85 |
| `llamacpp_gguf_q8_kv_cache_type_q8_0` | KV cache | 0/5 | 35.3% | 0 | 693.7s | 9.78 | 13 | 22 |
| `openai` | Reference | 4/5 | 88.2% | 1 | 479.1s | 32.47 | 131 | 131 |

## 5. Recommendations for Further Improvements

- Sweep `n_threads`. The current local runs use `n_threads=4`; there may be a better point for WSL2 and Docker CPU scheduling.
- Retest vLLM AWQ/GPTQ on a machine with more CPU cores, RAM, or GPU acceleration. The local laptop was not enough for a fair comparison.
- Add repeated runs per profile to separate real improvements from stochastic agent behavior.
- Improve the benchmark success contract so "all checks passed but task failed" cannot happen silently.
- Would also allocate more time and scrutiny into analyzing results for this study.
