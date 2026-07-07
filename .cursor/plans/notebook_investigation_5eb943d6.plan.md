---
name: notebook investigation
overview: Create a notebook-centered investigation that turns the existing benchmark JSONs into aggregate tables, iteration comparisons, and a focused deep dive on cases where benchmark checks pass but agent-level success fails.
todos:
  - id: create-notebook
    content: Create `notebooks/openclaw_results_investigation.ipynb` with data-loading, normalization, and narrative sections.
    status: completed
  - id: aggregate-tables
    content: Build profile-level and iteration-level aggregate tables including totals, distributions, pass/check semantics, tool metrics, timeout metrics, and token metrics.
    status: completed
  - id: deep-dive
    content: Add a task-focused deep dive, defaulting to `complex_multifiletest_stock`, with per-profile check outcomes and failure evidence.
    status: completed
  - id: semantics-analysis
    content: Add focused analysis of cases where checks pass or partially pass while `task_success` remains false.
    status: completed
  - id: visuals-validation
    content: Add concise plots and verify the notebook executes with the project notebook dependencies.
    status: completed
isProject: false
---

# Notebook Investigation Plan

## Scope
Build a new notebook at [`notebooks/openclaw_results_investigation.ipynb`](/home/faiq0913/ASSESSMENTS/2026-intel-senior-genai-software-engineer/notebooks/openclaw_results_investigation.ipynb). It will use existing full-run JSON files from [`benchmarks/results`](/home/faiq0913/ASSESSMENTS/2026-intel-senior-genai-software-engineer/benchmarks/results), task definitions from [`benchmarks/tasks`](/home/faiq0913/ASSESSMENTS/2026-intel-senior-genai-software-engineer/benchmarks/tasks), and notebook packages already available in [`pyproject.toml`](/home/faiq0913/ASSESSMENTS/2026-intel-senior-genai-software-engineer/pyproject.toml): pandas, matplotlib, seaborn, jq, and Jupyter.

## Notebook Structure
Use a data-first notebook with executable cells and light commentary. Keep interpretation blocks short so the fuller narrative can move into the final write-up.

1. Load and normalize all `*__all_tasks.json` files.
   - Parse profile metadata, aggregate blocks, per-task rows, `check_details`, `openclaw_stdout`, `openclaw_stderr`, and transcript snippets.
   - Flatten into two primary DataFrames: `runs_df` for profile-level aggregates and `tasks_df` for profile-task outcomes.

2. Define iteration groups explicitly.
   - Baseline local: `llamacpp_gguf_q8`.
   - Quantization sweep: `llamacpp_gguf_q4`, `llamacpp_gguf_q5`, `llamacpp_gguf_q8`.
   - Batch-size sweep: `llamacpp_gguf_q8_nbatch_128`, `llamacpp_gguf_q8_nbatch_1024`, `llamacpp_gguf_q8_nbatch_2048`.
   - KV cache sweep: `llamacpp_gguf_q8_kv_cache_type_q4_0`, `llamacpp_gguf_q8_kv_cache_type_q8_0`.
   - Reference baseline: `openai_baseline` / model profile `openai`.

3. Tabulate aggregates, not just averages.
   - Include task count, task successes, task success rate, total checks passed, total checks available, check pass rate, timeout count, agent completion count, total wall time, median wall time, p90 wall time, min/max wall time, total tool calls, total tool failures, median tool calls, total prompt/completion/tokens, weighted tokens/sec, and mean tokens/sec.
   - Add derived ratios: checks-passed-but-task-failed count, timeout-with-checks-passed count, tool failure rate, and rounds per successful task.

4. Visualize iteration outcomes.
   - Use compact bar charts for task success rate, aggregate check pass rate, total wall time, timeout count, and weighted tokens/sec.
   - Use a task-by-profile heatmap showing `PASS`, `FAIL`, `TIMEOUT`, and `CHECKS_PASS_BUT_TASK_FAIL` semantics.
   - Keep visuals focused on comparison, not decorative plotting.

5. Deep dive on one specific task from [`benchmarks/tasks`](/home/faiq0913/ASSESSMENTS/2026-intel-senior-genai-software-engineer/benchmarks/tasks).
   - Default target: [`benchmarks/tasks/complex_multifiletest_stock.yaml`](/home/faiq0913/ASSESSMENTS/2026-intel-senior-genai-software-engineer/benchmarks/tasks/complex_multifiletest_stock.yaml), because it is complex, multifile, test-generation oriented, and consistently exposes the difference between generated artifacts, command success, coverage, and agent completion.
   - For each profile, show expected files/checks, which checks passed, generated workspace artifacts when present, stdout/stderr excerpts, transcript snippets, tool failures, timeout phase, and stopping reason.

6. Analyze completion-semantics failures.
   - Create a filtered view where `checks_passed_count == checks_total` but `task_success == false`, plus near misses like `checks_passed_count > 0`, `agent_timed_out == true`, or `stop_reason in ['end_turn', '']`.
   - Add compact categorical labels for likely failure modes: provider timeout after useful work, yielded/end-turn without final verification, missing or wrong benchmark verification call, gateway/tool failure, and task-level checks partially satisfied.
   - Tie each category to concrete profiles and tasks using tables and short excerpts.

7. Add a short findings stub for later write-up.
   - Capture concise bullets only: best local profile, strongest aggregate pattern, and notable completion-semantics examples.
   - Avoid long-form recommendations or prose-heavy interpretation in the notebook.

## Validation
Run the notebook or a matching notebook smoke test with `uv run --group notebooks jupyter nbconvert --to notebook --execute notebooks/openclaw_results_investigation.ipynb --output /tmp/openclaw_results_investigation.executed.ipynb` after implementation. The notebook should execute from a clean checkout using only committed JSON/task/config files and should not depend on live OpenClaw services.