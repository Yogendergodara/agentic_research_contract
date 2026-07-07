"""Token-accurate Mistral request pacing: max 1/s and max 15 per rolling 60s window."""

from __future__ import annotations

import asyncio
import os
import time
from collections import deque
from dataclasses import dataclass, field


def _env_float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class _LimiterState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    window: deque[float] = field(default_factory=deque)
    last_acquire_mono: float = 0.0
    total_acquired: int = 0
    total_wait_seconds: float = 0.0
    minute_waits: int = 0
    second_waits: int = 0


_state = _LimiterState()


def _limits() -> tuple[float, int, float, float]:
    """Return (min_interval_seconds, max_per_minute, safety_buffer, window_seconds)."""
    per_second = max(0.1, _env_float("MISTRAL_RATE_LIMIT_PER_SECOND", 1.0))
    per_minute = max(1, _env_int("MISTRAL_RATE_LIMIT_PER_MINUTE", 15))
    buffer = max(0.0, _env_float("MISTRAL_RATE_LIMIT_BUFFER_SECONDS", 0.05))
    window = max(1.0, _env_float("MISTRAL_RATE_LIMIT_WINDOW_SECONDS", 60.0))
    return 1.0 / per_second, per_minute, buffer, window


def _next_wait_seconds(
    now: float,
    *,
    min_interval: float,
    max_per_minute: int,
    buffer: float,
    window_seconds: float,
) -> float:
    while _state.window and now - _state.window[0] >= window_seconds:
        _state.window.popleft()

    minute_wait = 0.0
    if len(_state.window) >= max_per_minute:
        minute_wait = max(0.0, window_seconds - (now - _state.window[0]) + buffer)

    second_wait = 0.0
    if _state.last_acquire_mono > 0.0:
        elapsed = now - _state.last_acquire_mono
        if elapsed < min_interval:
            second_wait = min_interval - elapsed

    return max(minute_wait, second_wait)


async def acquire_slot() -> float:
    """Block until a Mistral request slot is available. Returns total wait seconds."""
    min_interval, max_per_minute, buffer, window_seconds = _limits()
    total_wait = 0.0

    async with _state.lock:
        while True:
            now = time.monotonic()
            wait = _next_wait_seconds(
                now,
                min_interval=min_interval,
                max_per_minute=max_per_minute,
                buffer=buffer,
                window_seconds=window_seconds,
            )
            if wait <= 0.001:
                break
            if _state.window and len(_state.window) >= max_per_minute:
                _state.minute_waits += 1
            elif _state.last_acquire_mono > 0.0:
                _state.second_waits += 1
            total_wait += wait
            await asyncio.sleep(wait)

        now = time.monotonic()
        while _state.window and now - _state.window[0] >= window_seconds:
            _state.window.popleft()
        _state.window.append(now)
        _state.last_acquire_mono = now
        _state.total_acquired += 1
        _state.total_wait_seconds += total_wait

    return total_wait


def get_stats() -> dict[str, int | float]:
    """Observability: requests acquired and proactive wait time."""
    min_interval, max_per_minute, _, window_seconds = _limits()
    return {
        "mistral_rate_limit_acquired": _state.total_acquired,
        "mistral_rate_limit_wait_seconds": round(_state.total_wait_seconds, 3),
        "mistral_rate_limit_minute_waits": _state.minute_waits,
        "mistral_rate_limit_second_waits": _state.second_waits,
        "mistral_rate_limit_window_count": len(_state.window),
        "mistral_rate_limit_per_second": round(1.0 / min_interval, 3),
        "mistral_rate_limit_per_minute": max_per_minute,
        "mistral_rate_limit_window_seconds": window_seconds,
    }


def reset() -> None:
    """Clear counters (tests and new review runs)."""
    _state.window.clear()
    _state.last_acquire_mono = 0.0
    _state.total_acquired = 0
    _state.total_wait_seconds = 0.0
    _state.minute_waits = 0
    _state.second_waits = 0
