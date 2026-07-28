"""Phase A multi_retrieval expansion flag behavior."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from review_agent.config import ReviewSettings
from review_agent.services.multi_retrieval import _resolve_filter_document_ids


@pytest.mark.asyncio
async def test_category_filter_uses_expanded_only_when_flagged() -> None:
    doc_id = uuid4()
    client = MagicMock()
    client.list_policy_ids_by_categories = AsyncMock(return_value=[doc_id])

    cfg_off = ReviewSettings(
        retrieval_use_categories_expanded=False,
        retrieval_category_hard_filter=True,
    )
    _, meta_off = await _resolve_filter_document_ids(
        client,
        tenant_id="t",
        categories=["fees"],
        contract_type=None,
        scope_document_ids=None,
        category_hard_filter=True,
        cfg=cfg_off,
    )
    assert meta_off.get("use_categories_expanded") is False
    client.list_policy_ids_by_categories.assert_awaited_with(
        "t",
        ["fees"],
        contract_type=None,
    )

    client.list_policy_ids_by_categories.reset_mock()
    cfg_on = ReviewSettings(
        retrieval_use_categories_expanded=True,
        retrieval_category_hard_filter=True,
    )
    _, meta_on = await _resolve_filter_document_ids(
        client,
        tenant_id="t",
        categories=["fees"],
        contract_type=None,
        scope_document_ids=None,
        category_hard_filter=True,
        cfg=cfg_on,
    )
    assert meta_on.get("use_categories_expanded") is True
    assert "payment" in meta_on.get("categories_after_expand", [])
    called_cats = client.list_policy_ids_by_categories.await_args.args[1]
    assert called_cats == ["fees", "payment"]


def test_multi_retrieval_flag_default_off() -> None:
    assert ReviewSettings().retrieval_use_categories_expanded is False
