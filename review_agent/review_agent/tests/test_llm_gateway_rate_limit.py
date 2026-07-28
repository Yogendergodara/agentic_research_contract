"""Tests for global LLM concurrency and 429 backoff (Phase 21 P0)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from review_agent.models import llm_gateway


class _DummyResult(BaseModel):
    value: str = "ok"


class _FakeStructured:
    def __init__(self, parent: "_FakeModel") -> None:
        self._parent = parent

    async def ainvoke(self, _messages: Any) -> _DummyResult:
        self._parent.structured_calls += 1
        if self._parent.structured_failures:
            exc = self._parent.structured_failures.pop(0)
            raise exc
        return _DummyResult()


class _FakeModel:
    def __init__(
        self,
        *,
        structured_failures: list[BaseException] | None = None,
        plain_failures: list[BaseException] | None = None,
        invoke_delay: float = 0.0,
    ) -> None:
        self.structured_failures = list(structured_failures or [])
        self.plain_failures = list(plain_failures or [])
        self.structured_calls = 0
        self.plain_calls = 0
        self.invoke_delay = invoke_delay
        self.concurrent = 0
        self.max_concurrent = 0

    def with_structured_output(self, _schema: type[BaseModel]) -> _FakeStructured:
        return _FakeStructured(self)

    async def ainvoke(self, _messages: Any) -> Any:
        self.plain_calls += 1
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            if self.invoke_delay:
                await asyncio.sleep(self.invoke_delay)
            if self.plain_failures:
                raise self.plain_failures.pop(0)
            class _Resp:
                content = '{"value": "fallback"}'

            return _Resp()
        finally:
            self.concurrent -= 1


@pytest.fixture(autouse=True)
def _reset_limiter(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_GLOBAL_CONCURRENCY", "2")
    monkeypatch.setenv("LLM_RATE_LIMIT_MAX_RETRIES", "3")
    from review_agent.config import get_settings

    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()
    yield
    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()


def test_is_rate_limit_mistral_1300():
    exc = RuntimeError(
        'Error response 429 while fetching https://api.mistral.ai/v1/chat/completions: '
        '{"object":"error","message":"Rate limit exceeded","type":"rate_limited","code":"1300"}'
    )
    assert llm_gateway._is_rate_limit_error(exc) is True


def test_is_rate_limit_httpx_429():
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(429, request=request)
    assert llm_gateway._is_rate_limit_error(httpx.HTTPStatusError("429", request=request, response=response))


def test_is_rate_limit_not_validation():
    assert llm_gateway._is_rate_limit_error(ValidationError.from_exception_data("x", [])) is False


@pytest.mark.asyncio
async def test_retry_succeeds_after_rate_limit(monkeypatch: pytest.MonkeyPatch):
    sleeps: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _fake_sleep)

    rate_exc = RuntimeError("rate_limited code 1300")
    model = _FakeModel(structured_failures=[rate_exc, rate_exc])

    result = await llm_gateway.invoke_structured(
        model,  # type: ignore[arg-type]
        _DummyResult,
        system="s",
        user="u",
    )
    assert result.value == "ok"
    assert model.structured_calls == 3
    assert len(sleeps) == 2
    stats = llm_gateway.get_llm_limiter_stats()
    assert stats["rate_limit_events"] == 1
    assert stats["rate_limit_retry_attempts"] == 2


@pytest.mark.asyncio
async def test_hot_posture_single_attempt_on_429(monkeypatch: pytest.MonkeyPatch):
    from review_agent.config import get_settings

    async def _noop_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _noop_sleep)
    monkeypatch.setenv("LLM_REVIEW_POSTURE_ENABLED", "true")

    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()
    limiter = llm_gateway._get_limiter()
    limiter.rate_limit_events = 3

    rate_exc = RuntimeError("HTTP 429 rate limit exceeded")
    model = _FakeModel(structured_failures=[rate_exc, rate_exc, rate_exc, rate_exc])

    with pytest.raises(RuntimeError, match="429"):
        await llm_gateway.invoke_structured(
            model,  # type: ignore[arg-type]
            _DummyResult,
            system="s",
            user="u",
        )
    assert model.structured_calls == 1
    stats = llm_gateway.get_llm_limiter_stats()
    assert stats["rate_limit_events"] == 4
    assert stats["rate_limit_retry_attempts"] == 1


@pytest.mark.asyncio
async def test_quota_429_does_not_trip_breaker_below_threshold(monkeypatch: pytest.MonkeyPatch):
    """A handful of transient 429s (below the sustained-quota threshold) must not trip the breaker."""
    from review_agent.config import get_settings
    from review_agent.resilience.circuit_breaker import get_llm_breaker, reset_all_breakers

    async def _noop_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _noop_sleep)
    reset_all_breakers()
    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()

    rate_exc = RuntimeError("HTTP 429 rate limit exceeded")
    model = _FakeModel(structured_failures=[rate_exc] * 100)

    with pytest.raises(RuntimeError, match="429"):
        await llm_gateway.invoke_structured(
            model,  # type: ignore[arg-type]
            _DummyResult,
            system="s",
            user="u",
        )

    assert get_llm_breaker().state == get_llm_breaker().CLOSED


@pytest.mark.asyncio
async def test_sustained_quota_429_eventually_trips_breaker(monkeypatch: pytest.MonkeyPatch):
    """Sustained 429 storms (>=5 quota events) should trip the breaker so callers fail fast (RC-8)."""
    from review_agent.config import get_settings
    from review_agent.resilience.circuit_breaker import get_llm_breaker, reset_all_breakers

    async def _noop_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _noop_sleep)
    reset_all_breakers()
    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()

    rate_exc = RuntimeError("HTTP 429 rate limit exceeded")
    model = _FakeModel(structured_failures=[rate_exc] * 100)

    try:
        for _ in range(20):
            with pytest.raises(RuntimeError, match="429"):
                await llm_gateway.invoke_structured(
                    model,  # type: ignore[arg-type]
                    _DummyResult,
                    system="s",
                    user="u",
                )
            if get_llm_breaker().state != get_llm_breaker().CLOSED:
                break

        assert get_llm_breaker().state == get_llm_breaker().OPEN
    finally:
        reset_all_breakers()


@pytest.mark.asyncio
async def test_retry_exhausted_raises(monkeypatch: pytest.MonkeyPatch):
    async def _noop_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _noop_sleep)

    rate_exc = RuntimeError("HTTP 429 rate limit exceeded")
    model = _FakeModel(structured_failures=[rate_exc, rate_exc, rate_exc, rate_exc])

    with pytest.raises(RuntimeError, match="429"):
        await llm_gateway.invoke_structured(
            model,  # type: ignore[arg-type]
            _DummyResult,
            system="s",
            user="u",
        )
    # RC-5: allowed_budget snapshotted at loop start; T1-A: one event per logical call.
    assert model.structured_calls == 4
    stats = llm_gateway.get_llm_limiter_stats()
    assert stats["rate_limit_events"] == 1
    assert stats["rate_limit_retry_attempts"] == 4


@pytest.mark.asyncio
async def test_non_rate_limit_no_retry():
    model = _FakeModel(
        structured_failures=[ValueError("bad schema")],
        plain_failures=[ValueError("bad json")],
    )

    with pytest.raises(ValueError, match="bad json"):
        await llm_gateway.invoke_structured(
            model,  # type: ignore[arg-type]
            _DummyResult,
            system="s",
            user="u",
        )
    assert model.structured_calls == 1
    assert model.plain_calls == 1
    assert llm_gateway.get_llm_limiter_stats()["rate_limit_events"] == 0


def test_retry_after_seconds_from_httpx_header():
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(429, request=request, headers={"retry-after": "45"})
    exc = httpx.HTTPStatusError("429", request=request, response=response)
    assert llm_gateway._retry_after_seconds(exc) == 45.0


def test_retry_after_ms_header():
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(429, request=request, headers={"retry-after-ms": "2500"})
    exc = httpx.HTTPStatusError("429", request=request, response=response)
    assert llm_gateway._retry_after_seconds(exc) == 2.5


def test_quota_retry_delay_caps_retry_after_at_max_backoff():
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(429, request=request, headers={"retry-after": "120"})
    exc = httpx.HTTPStatusError("429", request=request, response=response)
    delay = llm_gateway._quota_retry_delay_seconds(
        attempt=0,
        backoff_base_seconds=2.0,
        backoff_max_seconds=30.0,
        exc=exc,
    )
    assert delay <= 30.0
    assert delay >= 30.0 - 0.5  # max(retry_after, base+jitter) capped at 30


@pytest.mark.asyncio
async def test_retry_after_honored_when_below_max(monkeypatch: pytest.MonkeyPatch):
    sleeps: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(llm_gateway.asyncio, "sleep", _fake_sleep)
    monkeypatch.setenv("LLM_RATE_LIMIT_BACKOFF_MAX_SECONDS", "30")

    from review_agent.config import get_settings

    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()

    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(429, request=request, headers={"retry-after": "5"})
    rate_exc = httpx.HTTPStatusError("429", request=request, response=response)
    model = _FakeModel(structured_failures=[rate_exc])

    await llm_gateway.invoke_structured(
        model,  # type: ignore[arg-type]
        _DummyResult,
        system="s",
        user="u",
    )
    assert len(sleeps) == 1
    assert sleeps[0] >= 5.0
    assert sleeps[0] <= 30.0


@pytest.mark.asyncio
async def test_global_semaphore_limits_concurrency(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_GLOBAL_CONCURRENCY", "2")
    from review_agent.config import get_settings

    llm_gateway.reset_llm_limiter()
    get_settings.cache_clear()

    model = _FakeModel(invoke_delay=0.05)
    # Force structured path to fail non-rate-limit so plain ainvoke runs (tracks concurrency)
    model.structured_failures = [ValueError("use fallback")] * 10

    async def _run():
        return await llm_gateway.invoke_structured(
            model,  # type: ignore[arg-type]
            _DummyResult,
            system="s",
            user="u",
        )

    await asyncio.gather(*[_run() for _ in range(6)])
    assert model.max_concurrent <= 2
