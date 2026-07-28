from typing import Any

from dataclasses import dataclass, field

@dataclass
class OpenClawRunResult:
    wall_time_s: float = 0.0
    exit_code: int = 0
    completed: bool = False
    timed_out: bool = False
    timeout_phase: str = ""
    error_kind: str = ""
    agent_id: str = "main"
    llm_rounds: int = 0
    tool_calls: int = 0
    tool_failures: int = 0
    tool_names: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    stop_reason: str = ""
    final_assistant_text: str = ""
    execution_trace: dict[str, Any] | None = None
    transcript: list[dict[str, Any]] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""