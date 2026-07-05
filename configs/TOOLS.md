Available tools

- read
  Parameters:
    - file (required): Path to the file to read.

- write
  Parameters:
    - file (required): Path of the file to create or overwrite.
    - content (required): Complete file contents to write.

- edit
  Parameters:
    - file (required): File to modify.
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
