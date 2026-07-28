### Available Tools ###

- read
  Parameters:
    - path (required): Path to the file to read. Must be a file path (e.g. `/workspace/simple_hello/TASK.md`), not a directory.

- write
  Parameters:
    - path (required): Path of the file to create or overwrite.
    - content (required): Complete file contents to write.

- edit
  Parameters:
    - path (required): File to modify.
    - old_string (required): Exact text to search for.
    - new_string (required): Replacement text.
    - replace_all (optional): Replace every occurrence instead of only the first.

- apply_patch
  Parameters:
    - input (required): Structured patch containing one or more file additions, updates, moves, or deletions. Include *** Begin Patch and *** End Patch markers.

- exec
  Parameters:
    - command (required): Shell command to execute.
    - workdir (optional): Working directory for the command.
    - env (optional): Environment variables to add or override.
    - yieldMs (optional): Milliseconds before automatically moving a long-running command into the background.
    - background (optional): Start the command in the background immediately.
    - timeout (optional): Maximum execution time in seconds (0 disables the timeout).
    - pty (optional): Run inside a pseudo-terminal for interactive or TTY-only programs.
    - host (optional): Execution target (auto, sandbox, gateway, or node).
    - security (optional): Execution security level (deny, allowlist, or full).
    - ask (optional): Approval policy before execution (off, on-miss, or always).
    - node (optional): Node identifier when host=node.
    - elevated (optional): Request elevated host execution when permitted.

- toolSearch
  Parameters:
    - query (required): Natural language description of the tool you need.
    - category (optional): Restrict the search to a specific tool category.

- benchmark_verify
  Parameters:
    - checks_path (optional): Path to TASK_CHECKS.json. Defaults to /workspace/TASK_CHECKS.json.
  Use after making changes or running verification commands. If it reports all checks passed, stop immediately and provide the final summary.
  If benchmark_verify is not directly callable, use tool_search to find benchmark_verify, tool_describe to load its schema, then tool_call with that exact tool id.

### Rules ###

Important tool rules:
- Use these exact tool names only: read, write, edit, apply_patch, exec, toolSearch.
- Also use benchmark_verify when it is available.
- Do not call tool_call, tool_search, session, or process directly.
- If a tool fails because of bad parameters, reread this file and change the next call.
- Do not retry the same failed tool name with the same arguments.
