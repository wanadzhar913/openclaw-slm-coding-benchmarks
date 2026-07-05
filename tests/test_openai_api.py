"""Smoke tests for OpenAI-compatible LLM server endpoints."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

import pytest
from openai import OpenAI

BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:8080/v1").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "qwen3.5-0.8b")
API_KEY = os.getenv("LLM_API_KEY", "local-key")
TIMEOUT = float(os.getenv("LLM_TEST_TIMEOUT", "60"))


def _server_reachable() -> bool:
    try:
        with urllib.request.urlopen(f"{BASE_URL}/models", timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


requires_server = pytest.mark.skipif(
    not _server_reachable(),
    reason=f"LLM server not reachable at {BASE_URL}",
)


def _assistant_text(message) -> str:
    content = message.content or ""
    if content.strip():
        return content
    reasoning = getattr(message, "reasoning_content", None) or ""
    return reasoning


@pytest.fixture
def client() -> OpenAI:
    return OpenAI(base_url=BASE_URL, api_key=API_KEY, timeout=TIMEOUT)


@requires_server
def test_models_endpoint_matches_openai_shape() -> None:
    with urllib.request.urlopen(f"{BASE_URL}/models", timeout=5) as response:
        data = json.loads(response.read())
    assert data["object"] == "list"
    assert isinstance(data["data"], list)
    assert data["data"], "expected at least one model"

    model = data["data"][0]
    assert model["object"] == "model"
    assert isinstance(model["id"], str) and model["id"]
    assert isinstance(model["created"], int)


@requires_server
def test_completions_endpoint_returns_openai_fields(client: OpenAI) -> None:
    completion = client.completions.create(
        model=MODEL,
        prompt="Reply with exactly: ok",
        max_tokens=8,
        temperature=0,
    )

    assert completion.object == "text_completion"
    assert completion.choices
    assert isinstance(completion.choices[0].text, str)
    assert completion.choices[0].text.strip()
    assert completion.usage is not None
    assert completion.usage.prompt_tokens >= 1
    assert completion.usage.completion_tokens >= 1


@requires_server
def test_chat_completions_endpoint_returns_openai_fields(client: OpenAI) -> None:
    completion = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": "Reply with exactly: ok"}],
        max_tokens=16,
        temperature=0,
        extra_body={
            "chat_template_kwargs": {"enable_thinking": False},
            "reasoning_format": "none",
        },
    )

    assert completion.object == "chat.completion"
    assert completion.choices
    message = completion.choices[0].message
    assert message.role == "assistant"
    assistant_text = _assistant_text(message)
    assert isinstance(assistant_text, str) and assistant_text.strip()
    assert completion.usage is not None
    assert completion.usage.prompt_tokens >= 1
    assert completion.usage.completion_tokens >= 1
