"""Tests for platform orch LLM HTTP 429 retry helper."""

from __future__ import annotations

import pytest
import httpx

from legal_ai_platform.review_orch.llm_http_retry import (
    LlmHttpRetryError,
    post_chat_completions_with_retry,
)


class _FakeResponse:
    def __init__(self, status_code: int, *, json_data: dict | None = None, headers: dict | None = None) -> None:
        self.status_code = status_code
        self._json_data = json_data or {}
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://example.test/v1/chat/completions")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("error", request=request, response=response)

    def json(self) -> dict:
        return self._json_data

    @property
    def text(self) -> str:
        return ""


class _FakeClient:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls = 0

    async def post(self, *args, **kwargs):
        self.calls += 1
        if not self._responses:
            raise AssertionError("no more fake responses")
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_retry_succeeds_after_429(monkeypatch: pytest.MonkeyPatch):
    sleeps: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(
        "legal_ai_platform.review_orch.llm_http_retry.asyncio.sleep",
        _fake_sleep,
    )

    client = _FakeClient(
        [
            _FakeResponse(429, headers={"retry-after": "0"}),
            _FakeResponse(200, json_data={"choices": [{"message": {"content": "ok"}}]}),
        ]
    )
    data, retry_count = await post_chat_completions_with_retry(
        client=client,  # type: ignore[arg-type]
        url="https://example.test/v1/chat/completions",
        headers={},
        payload={},
        max_retries=2,
        backoff_base_seconds=2.0,
        backoff_max_seconds=8.0,
    )
    assert client.calls == 2
    assert retry_count == 1
    assert data["choices"][0]["message"]["content"] == "ok"
    assert sleeps


@pytest.mark.asyncio
async def test_retry_exhausted_on_429(monkeypatch: pytest.MonkeyPatch):
    async def _fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(
        "legal_ai_platform.review_orch.llm_http_retry.asyncio.sleep",
        _fake_sleep,
    )

    client = _FakeClient([_FakeResponse(429)] * 3)
    with pytest.raises(LlmHttpRetryError) as exc_info:
        await post_chat_completions_with_retry(
            client=client,  # type: ignore[arg-type]
            url="https://example.test/v1/chat/completions",
            headers={},
            payload={},
            max_retries=2,
            backoff_base_seconds=2.0,
            backoff_max_seconds=8.0,
        )
    assert exc_info.value.fail_reason == "rate_limit"
    assert client.calls == 3


@pytest.mark.asyncio
async def test_timeout_not_retried():
    class _TimeoutClient:
        async def post(self, *args, **kwargs):
            raise httpx.TimeoutException("timed out")

    with pytest.raises(LlmHttpRetryError) as exc_info:
        await post_chat_completions_with_retry(
            client=_TimeoutClient(),  # type: ignore[arg-type]
            url="https://example.test/v1/chat/completions",
            headers={},
            payload={},
            max_retries=2,
            backoff_base_seconds=2.0,
            backoff_max_seconds=8.0,
        )
    assert exc_info.value.fail_reason == "timeout"
