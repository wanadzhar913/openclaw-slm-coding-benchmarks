# Benchmark Verify

OpenClaw tool plugin for benchmark runs.

The `benchmark_verify` tool reads `TASK_CHECKS.json`, runs checks with `cwd` set to
that file's parent directory (or an explicit `workspace` parameter), and tells the
agent to stop immediately when all checks pass.

When `checks_path` is omitted, the plugin reads `/workspace/.benchmark-active-task.json`
(written by the harness for the current multi-agent task) before falling back to
`/workspace/TASK_CHECKS.json`.
