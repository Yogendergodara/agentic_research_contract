"""M3 — embedding encode concurrency bound (threading.Semaphore)."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest

from document_core.config import get_settings
from document_core.embeddings import service as emb


@pytest.fixture(autouse=True)
def _reset_limiter(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EMBEDDING_MAX_CONCURRENCY", "2")
    get_settings.cache_clear()
    emb.reset_embed_concurrency_limiter()
    yield
    emb.reset_embed_concurrency_limiter()
    get_settings.cache_clear()


def test_config_embedding_max_concurrency_default() -> None:
    # Fresh settings without env override from fixture — check model default field.
    assert (
        type(get_settings()).model_fields["embedding_max_concurrency"].default == 2
    )


def test_embed_texts_respects_max_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    in_flight = 0
    max_seen = 0
    lock = threading.Lock()

    class _Vec(list):
        def tolist(self) -> list[float]:
            return list(self)

    class _FakeModel:
        def encode(self, prepared, normalize_embeddings=True):  # noqa: ANN001
            nonlocal in_flight, max_seen
            with lock:
                in_flight += 1
                max_seen = max(max_seen, in_flight)
            time.sleep(0.08)
            with lock:
                in_flight -= 1
            return [_Vec([0.1, 0.2, 0.3]) for _ in prepared]

    monkeypatch.setattr(emb, "_load_model", lambda name, dim: _FakeModel())

    def _one(i: int) -> list[list[float]] | None:
        return emb.embed_texts([f"text-{i}"], input_type="document")

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(_one, i) for i in range(6)]
        results = [f.result(timeout=5) for f in as_completed(futures)]

    assert all(r and len(r) == 1 for r in results)
    assert max_seen <= 2
    assert max_seen >= 1


def test_embed_texts_unlimited_when_concurrency_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBEDDING_MAX_CONCURRENCY", "0")
    get_settings.cache_clear()
    emb.reset_embed_concurrency_limiter()

    in_flight = 0
    max_seen = 0
    lock = threading.Lock()

    class _Vec(list):
        def tolist(self) -> list[float]:
            return list(self)

    class _FakeModel:
        def encode(self, prepared, normalize_embeddings=True):  # noqa: ANN001
            nonlocal in_flight, max_seen
            with lock:
                in_flight += 1
                max_seen = max(max_seen, in_flight)
            time.sleep(0.05)
            with lock:
                in_flight -= 1
            return [_Vec([0.0, 1.0]) for _ in prepared]

    monkeypatch.setattr(emb, "_load_model", lambda name, dim: _FakeModel())

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(emb.embed_texts, [f"t{i}"]) for i in range(4)]
        for f in as_completed(futures):
            assert f.result(timeout=5) is not None

    # Unlimited: should be able to exceed former bound of 2.
    assert max_seen > 2
