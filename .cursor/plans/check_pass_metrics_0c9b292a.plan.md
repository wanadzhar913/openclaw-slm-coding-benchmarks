---
name: Check Pass Metrics
overview: Add partial success metrics for benchmark success checks while preserving the existing task-level success semantics. This will make files like `benchmarks/results/openai_baseline__multifiletest_stock__complex.json` show both whole-task success and the portion of individual checks that passed.
todos:
  - id: update-check-return
    content: Change `run_checks` to compute total checks and passed check count.
    status: completed
  - id: write-task-metrics
    content: Add per-task `checks_total`, `checks_passed_count`, and `check_success_rate` to each result entry.
    status: completed
  - id: write-aggregate-metrics
    content: Add aggregate check-count metrics alongside existing `task_success_rate`.
    status: completed
  - id: validate-script
    content: Run Python syntax validation with `uv run`.
    status: completed
isProject: false
---

# Check Pass Metrics

## Goal
Add metrics that answer: "what portion of a task's `success_checks` passed?" while keeping `task_success_rate` as the existing whole-task metric.

## Approach
Update `src/run_openclaw_benchmark.py` so `run_checks(...)` returns structured check counts in addition to the existing boolean and detail strings.

Current behavior to preserve:
```python
success, check_details = run_checks(workspace, task.get("success_checks", []))
task_success = success and metrics.completed and not metrics.timed_out
```

Proposed result fields per task:
- `checks_total`: number of checks defined for the task
- `checks_passed_count`: number of checks that passed
- `check_success_rate`: `checks_passed_count / checks_total`, rounded to 3 decimals
- Existing `checks_passed`, `task_success`, and `check_details` remain unchanged

Proposed aggregate fields:
- `total_checks`: total checks across all tasks in the run
- `total_checks_passed`: total passed checks across all tasks
- `check_success_rate`: passed checks divided by total checks, rounded to 3 decimals
- Existing `task_success_rate` remains unchanged and continues to mean full-task pass rate

## Files To Change
- `src/run_openclaw_benchmark.py`

## Validation
Run a readonly/safe syntax check after implementation:
```bash
uv run python -m py_compile src/run_openclaw_benchmark.py
```

Optionally run one existing benchmark afterward to regenerate a result JSON and confirm the new fields appear.