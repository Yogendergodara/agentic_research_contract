"""Pinned tenant index generation for the lifetime of one review (P0-5)."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewIndexPin:
    tenant_id: str
    review_id: str
    index_generation: int
    index_fingerprint_hash: str = ""
    catalog_snapshot_hash: str = ""


_pin: ContextVar[ReviewIndexPin | None] = ContextVar("review_index_pin", default=None)


def bind_review_index_pin(pin: ReviewIndexPin) -> None:
    _pin.set(pin)


def clear_review_index_pin() -> None:
    _pin.set(None)


def current_review_index_pin() -> ReviewIndexPin | None:
    return _pin.get()


def pinned_index_generation() -> int | None:
    pin = current_review_index_pin()
    return pin.index_generation if pin is not None else None
