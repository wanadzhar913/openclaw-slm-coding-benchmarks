from typing import Any


def _usage_has_tokens(usage: dict[str, Any]) -> bool:
    for key in (
        "input",
        "output",
        "cacheRead",
        "cacheWrite",
        "total",
        "prompt_tokens",
        "completion_tokens",
        "input_tokens",
        "output_tokens",
        "promptTokens",
        "completionTokens",
        "totalTokens",
    ):
        value = usage.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return True
    return False


def _normalized_output_tokens(usage: dict[str, Any]) -> int:
    for key in ("output", "completion_tokens", "output_tokens", "completionTokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
    return 0