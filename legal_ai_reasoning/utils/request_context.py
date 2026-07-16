"""Request ID generation and correlation context."""

from __future__ import annotations

import uuid
from contextvars import ContextVar

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def generate_request_id() -> str:
    return str(uuid.uuid4())


def set_request_id(request_id: str) -> None:
    _request_id.set(request_id)


def get_request_id() -> str | None:
    return _request_id.get()


def resolve_request_id(header_value: str | None) -> str:
    request_id = header_value.strip() if header_value else generate_request_id()
    set_request_id(request_id)
    return request_id


def clear_request_context() -> None:
    _request_id.set(None)
