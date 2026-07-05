# Benchmark Verify

OpenClaw tool plugin for benchmark runs.

The `benchmark_verify` tool reads `/workspace/TASK_CHECKS.json`, runs the same
success checks as the Python harness, and tells the agent to stop immediately
when all checks pass.
