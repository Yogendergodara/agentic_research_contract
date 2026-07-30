"""Unit tests for embedding vector normalization and query vector validation."""

import math
from document_core.embeddings.remote import _normalize
from document_core.store.pgvector_store import _is_valid_query_vector


def test_normalize_valid_vector():
    vec = [3.0, 4.0]
    norm = _normalize(vec)
    assert norm is not None
    assert math.isclose(norm[0], 0.6)
    assert math.isclose(norm[1], 0.8)


def test_normalize_zero_vector_returns_none():
    vec = [0.0, 0.0, 0.0]
    assert _normalize(vec) is None


def test_normalize_non_finite_returns_none():
    vec = [1.0, float("nan"), 3.0]
    assert _normalize(vec) is None
    vec_inf = [1.0, float("inf"), 3.0]
    assert _normalize(vec_inf) is None


def test_is_valid_query_vector():
    assert _is_valid_query_vector([0.1, 0.2, 0.3]) is True
    assert _is_valid_query_vector(None) is False
    assert _is_valid_query_vector([]) is False
    assert _is_valid_query_vector([0.0, 0.0, 0.0]) is False
    assert _is_valid_query_vector([1.0, float("nan")]) is False
    assert _is_valid_query_vector([1.0, float("inf")]) is False
