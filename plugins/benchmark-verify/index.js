import { exec } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { promisify } from "node:util";

import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";

const execAsync = promisify(exec);
const DEFAULT_CHECKS_PATH = "/workspace/TASK_CHECKS.json";
const ACTIVE_TASK_HINT_PATH = "/workspace/.benchmark-active-task.json";

function readActiveTaskHint() {
  if (!existsSync(ACTIVE_TASK_HINT_PATH)) {
    return null;
  }
  try {
    const data = JSON.parse(readFileSync(ACTIVE_TASK_HINT_PATH, "utf8"));
    if (data && typeof data.checks_path === "string") {
      const checksPath = path.resolve(String(data.checks_path));
      const workspace = path.resolve(
        String(data.task_path || path.dirname(data.checks_path)),
      );
      return { checksPath, workspace };
    }
  } catch {
    return null;
  }
  return null;
}

function resolveBenchmarkPaths(params) {
  const explicitWorkspace = params.workspace
    ? path.resolve(String(params.workspace))
    : null;
  let checksPath;
  if (params.checks_path) {
    checksPath = path.resolve(String(params.checks_path));
  } else if (explicitWorkspace) {
    checksPath = path.join(explicitWorkspace, "TASK_CHECKS.json");
  } else {
    const hint = readActiveTaskHint();
    if (hint) {
      return hint;
    }
    checksPath = DEFAULT_CHECKS_PATH;
  }
  const workspace = explicitWorkspace ?? path.dirname(checksPath);
  return { checksPath, workspace };
}

function resolveInsideWorkspace(workspace, relativePath) {
  const resolved = path.resolve(workspace, relativePath);
  const workspaceWithSep = workspace.endsWith(path.sep) ? workspace : `${workspace}${path.sep}`;
  if (resolved !== workspace && !resolved.startsWith(workspaceWithSep)) {
    throw new Error(`Path escapes workspace: ${relativePath}`);
  }
  return resolved;
}

function loadChecks(checksPath) {
  if (!existsSync(checksPath)) {
    throw new Error(`Checks file not found: ${checksPath}`);
  }
  const raw = readFileSync(checksPath, "utf8");
  const data = JSON.parse(raw);
  if (!data || !Array.isArray(data.success_checks)) {
    throw new Error(`Invalid checks file: ${checksPath}`);
  }
  return data.success_checks;
}

async function runCommandCheck(workspace, check) {
  const timeout = Number.isFinite(check.timeout_seconds) ? check.timeout_seconds : 60;
  const result = await execAsync(check.command, {
    cwd: workspace,
    timeout: Math.max(1, timeout) * 1000,
    shell: "/bin/sh",
  });
  return `${result.stdout || ""}${result.stderr || ""}`;
}

async function runCheck(workspace, check) {
  switch (check.type) {
    case "file_exists": {
      const target = resolveInsideWorkspace(workspace, check.path);
      return {
        passed: existsSync(target),
        detail: existsSync(target) ? `PASSED: file_exists ${check.path}` : `FAILED: file_exists ${check.path}`,
      };
    }
    case "file_contains": {
      const target = resolveInsideWorkspace(workspace, check.path);
      if (!existsSync(target)) {
        return { passed: false, detail: `FAILED: file_contains missing ${check.path}` };
      }
      const text = readFileSync(target, "utf8");
      const passed = text.includes(String(check.substring ?? ""));
      return {
        passed,
        detail: passed
          ? `PASSED: file_contains ${check.path}`
          : `FAILED: file_contains ${check.path}`,
      };
    }
    case "command_succeeds": {
      try {
        await runCommandCheck(workspace, check);
        return { passed: true, detail: `PASSED: command_succeeds ${check.command}` };
      } catch (error) {
        return {
          passed: false,
          detail: `FAILED: command_succeeds ${check.command}: ${String(error.message || error)}`,
        };
      }
    }
    case "command_output_contains": {
      try {
        const output = await runCommandCheck(workspace, check);
        const passed = output.includes(String(check.substring ?? ""));
        return {
          passed,
          detail: passed
            ? `PASSED: command_output_contains ${check.command}`
            : `FAILED: command_output_contains ${check.command}`,
        };
      } catch (error) {
        return {
          passed: false,
          detail: `FAILED: command_output_contains ${check.command}: ${String(error.message || error)}`,
        };
      }
    }
    default:
      return { passed: false, detail: `FAILED: unknown check type ${check.type}` };
  }
}

export default definePluginEntry({
  id: "benchmark-verify",
  name: "Benchmark Verify",
  description: "Runs benchmark task success checks from TASK_CHECKS.json.",
  register(api) {
    api.registerTool({
      name: "benchmark_verify",
      label: "Benchmark Verify",
      description:
        "Run the benchmark success checks. If all checks pass, stop immediately with a final summary.",
      parameters: {
        type: "object",
        additionalProperties: false,
        properties: {
          workspace: {
            type: "string",
            description:
              "Task workspace directory for check cwd and relative paths. Defaults to the parent directory of checks_path.",
          },
          checks_path: {
            type: "string",
            description:
              "Path to TASK_CHECKS.json. Defaults to <workspace>/TASK_CHECKS.json when workspace is set, otherwise the active task hint at /workspace/.benchmark-active-task.json, then /workspace/TASK_CHECKS.json.",
          },
        },
      },
      async execute(_toolCallId, params, signal) {
        signal?.throwIfAborted();
        const { checksPath, workspace } = resolveBenchmarkPaths(params);
        const checks = loadChecks(checksPath);
        const results = [];
        for (const check of checks) {
          signal?.throwIfAborted();
          results.push(await runCheck(workspace, check));
        }
        const passed = results.every((result) => result.passed);
        const details = results.map((result) => result.detail);
        const status = passed ? "passed" : "failed";
        const instruction = passed
          ? "ALL BENCHMARK CHECKS PASSED. STOP NOW. Produce the final answer without more tool calls."
          : "Benchmark checks failed. Fix the failed checks, then call benchmark_verify again.";
        return {
          content: [
            {
              type: "text",
              text: `${instruction}\n\nStatus: ${status}\n${details.join("\n")}`,
            },
          ],
          details: {
            status,
            passed,
            details,
          },
        };
      },
    });
  },
});
