"""Tests for proactive Mistral rate limiter."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from mistral_rate_limit.limiter import acquire_slot, get_stats, reset


@pytest.fixture(autouse=True)
def _clean_limiter(monkeypatch):
    reset()
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_PER_SECOND", "10")
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_PER_MINUTE", "15")
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_BUFFER_SECONDS", "0.01")
    yield
    reset()


@pytest.mark.asyncio
async def test_enforces_per_second_spacing(monkeypatch):
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_PER_SECOND", "2")
    reset()
    t0 = time.monotonic()
    await acquire_slot()
    await acquire_slot()
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.45
    assert get_stats()["mistral_rate_limit_acquired"] == 2


@pytest.mark.asyncio
async def test_enforces_per_minute_cap(monkeypatch):
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_PER_SECOND", "100")
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_PER_MINUTE", "3")
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_WINDOW_SECONDS", "1")
    reset()
    for _ in range(3):
        await acquire_slot()
    t0 = time.monotonic()
    await acquire_slot()
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.5
    assert get_stats()["mistral_rate_limit_acquired"] == 4


@pytest.mark.asyncio
async def test_concurrent_acquires_serialize(monkeypatch):
    monkeypatch.setenv("MISTRAL_RATE_LIMIT_PER_SECOND", "5")
    reset()

    async def _one():
        await acquire_slot()

    t0 = time.monotonic()
    await asyncio.gather(_one(), _one(), _one())
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.35
    assert get_stats()["mistral_rate_limit_acquired"] == 3


def test_reset_clears_stats():
    reset()
    assert get_stats()["mistral_rate_limit_acquired"] == 0
