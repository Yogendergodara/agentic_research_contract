"""M2a — timeout-bounded embedding warmup."""

from __future__ import annotations

import asyncio

import pytest

from document_core.embeddings import service as emb


def test_warm_embeddings_skipped_when_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emb, "embeddings_available", lambda: False)
    out = emb.warm_embeddings()
    assert out["warmed"] is False
    assert out["skipped"] is True
    assert out["reason"] == "embeddings_unavailable"


def test_warm_embeddings_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emb, "embeddings_available", lambda: True)

    class _Settings:
        embedding_model = "mock-model"
        embedding_truncate_dim = None

    monkeypatch.setattr(emb, "get_settings", lambda: _Settings())
    monkeypatch.setattr(emb, "_load_model", lambda name, dim: object())
    monkeypatch.setattr(emb, "embed_query", lambda text: [0.1, 0.2, 0.3])
    out = emb.warm_embeddings()
    assert out["warmed"] is True
    assert out["dim"] == 3
    assert int(out["latency_ms"]) >= 0


def test_warm_embeddings_handles_embed_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emb, "embeddings_available", lambda: True)

    class _Settings:
        embedding_model = "mock-model"
        embedding_truncate_dim = None

    monkeypatch.setattr(emb, "get_settings", lambda: _Settings())
    monkeypatch.setattr(emb, "_load_model", lambda name, dim: object())

    def _boom(_text: str):
        raise RuntimeError("encode failed")

    monkeypatch.setattr(emb, "embed_query", _boom)
    out = emb.warm_embeddings()
    assert out["warmed"] is False
    assert "error:" in str(out["reason"])


@pytest.mark.asyncio
async def test_run_bounded_warmup_disabled() -> None:
    out = await emb.run_bounded_embed_warmup(enabled=False, timeout_seconds=45.0)
    assert out["warmed"] is False
    assert out["skipped"] is True
    assert out["reason"] == "warmup_disabled"


@pytest.mark.asyncio
async def test_run_bounded_warmup_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emb, "embeddings_available", lambda: True)

    def _hang() -> dict:
        import time

        time.sleep(2.0)
        return {"warmed": True, "latency_ms": 2000}

    monkeypatch.setattr(emb, "warm_embeddings", _hang)
    out = await emb.run_bounded_embed_warmup(enabled=True, timeout_seconds=0.2)
    assert out["warmed"] is False
    assert out["reason"] == "timeout"


@pytest.mark.asyncio
async def test_run_bounded_warmup_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(emb, "embeddings_available", lambda: True)
    monkeypatch.setattr(
        emb,
        "warm_embeddings",
        lambda: {"warmed": True, "skipped": False, "reason": "ok", "latency_ms": 12, "dim": 8},
    )
    out = await emb.run_bounded_embed_warmup(enabled=True, timeout_seconds=5.0)
    assert out["warmed"] is True
    assert out["dim"] == 8
