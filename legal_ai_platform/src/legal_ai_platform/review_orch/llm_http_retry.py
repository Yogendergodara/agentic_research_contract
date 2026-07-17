"""Shared HTTP retry for platform small LLMs (intent + Case 1 QA) — 429 only."""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass

import httpx


@dataclass
class LlmHttpRetryError(Exception):
    """Non-retryable or exhausted retry failure from chat completions POST."""

    message: str
    fail_reason: str
    retry_count: int = 0

    def __str__(self) -> str:
        return self.message


def is_rate_limit_error(exc: BaseException) -> bool:
    """Detect provider rate limits (Mistral 1300, HTTP 429, etc.)."""
    seen: set[int] = set()
    current: BaseException | None = exc
    depth = 0
    while current is not None and id(current) not in seen and depth < 8:
        seen.add(id(current))
        depth += 1
        if isinstance(current, httpx.HTTPStatusError):
            if current.response.status_code == 429:
                return True
        text = str(current).lower()
        if (
            "429" in text
            or "rate limit" in text
            or "rate_limited" in text
            or '"code":"1300"' in text
            or "'code':'1300'" in text
            or '"code": "1300"' in text
        ):
            return True
        current = current.__cause__ or current.__context__
    return False


def is_rate_limit_response(response: httpx.Response) -> bool:
    if response.status_code == 429:
        return True
    try:
        text = response.text.lower()
    except Exception:  # noqa: BLE001
        return False
    return (
        "rate limit" in text
        or "rate_limited" in text
        or '"code":"1300"' in text
        or '"code": "1300"' in text
    )


def retry_after_seconds(exc: BaseException) -> float | None:
    """Parse Retry-After / retry-after-ms from an HTTP 429 in the exception chain."""
    seen: set[int] = set()
    current: BaseException | None = exc
    depth = 0
    while current is not None and id(current) not in seen and depth < 8:
        seen.add(id(current))
        depth += 1
        if isinstance(current, httpx.HTTPStatusError) and current.response is not None:
            headers = current.response.headers
            for key in ("retry-after-ms", "retry-after"):
                raw = headers.get(key)
                if raw is None:
                    continue
                try:
                    value = float(str(raw).strip())
                except ValueError:
                    continue
                if key.endswith("-ms"):
                    return value / 1000.0
                return value
        current = current.__cause__ or current.__context__
    return None


def retry_after_from_response(response: httpx.Response) -> float | None:
    headers = response.headers
    for key in ("retry-after-ms", "retry-after"):
        raw = headers.get(key)
        if raw is None:
            continue
        try:
            value = float(str(raw).strip())
        except ValueError:
            continue
        if key.endswith("-ms"):
            return value / 1000.0
        return value
    return None


def quota_retry_delay_seconds(
    *,
    attempt: int,
    backoff_base_seconds: float,
    backoff_max_seconds: float,
    exc: BaseException | None = None,
    response: httpx.Response | None = None,
) -> float:
    delay = min(backoff_base_seconds * (2**attempt), backoff_max_seconds) + random.uniform(0, 0.5)
    retry_after: float | None = None
    if exc is not None:
        retry_after = retry_after_seconds(exc)
    elif response is not None:
        retry_after = retry_after_from_response(response)
    if retry_after is not None:
        delay = max(delay, retry_after)
    return min(delay, backoff_max_seconds)


async def post_chat_completions_with_retry(
    *,
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    payload: dict,
    max_retries: int,
    backoff_base_seconds: float,
    backoff_max_seconds: float,
) -> tuple[dict, int]:
    """POST chat/completions; retry only rate-limit errors. Returns (json_body, retry_count)."""
    retry_count = 0
    last_rate_response: httpx.Response | None = None

    for attempt in range(max_retries + 1):
        try:
            response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LlmHttpRetryError(
                "chat completions timeout",
                fail_reason="timeout",
                retry_count=retry_count,
            ) from exc
        except httpx.HTTPError as exc:
            if is_rate_limit_error(exc) and attempt < max_retries:
                retry_count += 1
                delay = quota_retry_delay_seconds(
                    attempt=attempt,
                    backoff_base_seconds=backoff_base_seconds,
                    backoff_max_seconds=backoff_max_seconds,
                    exc=exc,
                )
                await asyncio.sleep(delay)
                continue
            fail_reason = "rate_limit" if is_rate_limit_error(exc) else "http_error"
            raise LlmHttpRetryError(
                f"chat completions failed: {exc}",
                fail_reason=fail_reason,
                retry_count=retry_count,
            ) from exc

        if is_rate_limit_response(response):
            last_rate_response = response
            if attempt < max_retries:
                retry_count += 1
                delay = quota_retry_delay_seconds(
                    attempt=attempt,
                    backoff_base_seconds=backoff_base_seconds,
                    backoff_max_seconds=backoff_max_seconds,
                    response=response,
                )
                await asyncio.sleep(delay)
                continue
            raise LlmHttpRetryError(
                "chat completions rate limited",
                fail_reason="rate_limit",
                retry_count=retry_count,
            )

        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LlmHttpRetryError(
                f"chat completions http error: {exc}",
                fail_reason="http_error",
                retry_count=retry_count,
            ) from exc

        return response.json(), retry_count

    if last_rate_response is not None:
        raise LlmHttpRetryError(
            "chat completions rate limited",
            fail_reason="rate_limit",
            retry_count=retry_count,
        )
    raise LlmHttpRetryError(
        "chat completions retry loop exited",
        fail_reason="llm_error",
        retry_count=retry_count,
    )
