"""Unit tests for Case 3 ScopedReviewAgent and related helpers."""

from __future__ import annotations

from uuid import uuid4

import pytest

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from legal_ai_platform.agents.review.scoped_compare_llm import (
    FixedScopedCompareLLM,
    ScopedCompareResult,
)
from legal_ai_platform.agents.review.scoped_locate_llm import (
    FixedScopedLocateLLM,
    ScopedLocateResult,
)
from legal_ai_platform.agents.review.scoped_prompts import SCOPE_NOTE
from legal_ai_platform.agents.review.scoped_review_agent import (
    HIT_PREVIEW_MAX,
    IDS_ZERO_HITS_SUMMARY,
    INDEXED_ZERO_HITS_SUMMARY,
    ScopedReviewAgent,
    _build_policy_query,
    _filter_hits_by_score,
    _finalize_compare,
)
from legal_ai_platform.models.agent import AgentRequest, PolicyInput
from legal_ai_platform.services.adhoc_ingest import AdhocIngestResult


class _FakeDocClient:
    def __init__(
        self,
        hits: list[RetrievalHit] | None = None,
        *,
        fts_hits: list[RetrievalHit] | None = None,
    ) -> None:
        self.hits = hits or []
        self.fts_hits = fts_hits if fts_hits is not None else list(self.hits)
        self.search_calls = 0
        self.fts_calls = 0
        self.last_search = None
        self.deleted_refs: list[str] = []

    async def search_policy(self, request):
        self.search_calls += 1
        self.last_search = request
        return list(self.hits)

    async def search_policy_fts(self, request):
        self.fts_calls += 1
        self.last_search = request
        return list(self.fts_hits)

    async def sync_policies(self, request, *, timeout=None):
        raise AssertionError("sync_policies should be mocked via ingest patch")

    async def delete_policy(self, *, tenant_id: str, external_ref: str):
        self.deleted_refs.append(external_ref)
        return {"ok": True}


def _hit(text: str, *, score: float = 0.9) -> RetrievalHit:
    doc_id = uuid4()
    return RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="c1",
            document_id=doc_id,
            tenant_id="t1",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="2.1",
            section_path="2.1",
            title="Payment",
            text=text,
        ),
        score=score,
    )


@pytest.mark.asyncio
async def test_scoped_user_quote_zero_hits_no_compliant():
    client = _FakeDocClient(hits=[])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        locate_llm=FixedScopedLocateLLM(
            ScopedLocateResult(
                found=True,
                contract_quote="should not be used",
                section_id=None,
                section_title=None,
                confidence=1.0,
                not_found_reason=None,
                summary="unused",
            )
        ),
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="compliant",
                compliant=True,
                summary="should not run",
                policy_quotes=["x"],
                confidence=1.0,
            )
        ),
    )
    quote = "Customer shall pay undisputed invoices within forty-five (45) days of receipt."
    contract = f"2. PAYMENT\n2.1 {quote}\n"
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=contract,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-t1",
        )
    )
    assert response.success is True
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "insufficient_policy_evidence"
    assert sc["compliant"] is False
    assert sc["not_found_reason"] == "zero_policy_hits"
    assert sc["summary"] == IDS_ZERO_HITS_SUMMARY
    assert sc["scope_note"] == SCOPE_NOTE
    assert sc["full_review_recommended"] is True
    assert sc["outcome"] == "insufficient_policy_evidence"
    assert client.search_calls == 1
    assert client.fts_calls == 1  # empty vector → FTS fallback
    assert sc["retrieval_path"] == "fts_fallback"


@pytest.mark.asyncio
async def test_scoped_invalid_quote_skips_search():
    client = _FakeDocClient(hits=[_hit("net thirty (30) days")])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        locate_llm=FixedScopedLocateLLM(
            ScopedLocateResult(
                found=True,
                contract_quote="ignored",
                section_id=None,
                section_title=None,
                confidence=1.0,
                not_found_reason=None,
                summary="unused",
            )
        ),
    )
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text="Payment is due in thirty days.",
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": "this quote is not in the contract at all"},
            thread_id="scoped-t2",
        )
    )
    assert response.success is True
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "clause_not_found"
    assert sc["not_found_reason"] == "quote_not_in_contract"
    assert sc["scope_note"] == SCOPE_NOTE
    assert client.search_calls == 0


@pytest.mark.asyncio
async def test_scoped_compare_ungrounded_policy_quote_forced_insufficient():
    policy_text = "Standard payment terms shall be net thirty (30) days from invoice receipt."
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="compliant",
                compliant=True,
                summary="Looks fine.",
                policy_quotes=["invented policy text not in hits"],
                confidence=0.9,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match our policy?",
            contract_text=f"Payment: {quote}",
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-t3",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "insufficient_policy_evidence"
    assert sc["compliant"] is False
    assert sc["policy_quotes"] == []
    assert sc["scope_note"] == SCOPE_NOTE


@pytest.mark.asyncio
async def test_scoped_gap_with_grounded_policy_quote():
    policy_text = "Standard payment terms shall be net thirty (30) days from invoice receipt."
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="Contract allows 45 days; policy requires net 30.",
                policy_quotes=["net thirty (30) days from invoice receipt"],
                confidence=0.88,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days of receipt."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match our policy?",
            contract_text=f"2.1 {quote}",
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-t4",
        )
    )
    assert response.success is True
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "gap"
    assert sc["compliant"] is False
    assert sc["found_clause"] is True
    assert sc["policy_source"] == "ids"
    assert sc["full_review_recommended"] is True
    assert sc["outcome"] == "completed"
    assert sc["retrieval_path"] == "search_policy"
    assert "net thirty (30) days" in sc["policy_quotes"][0]
    assert sc["scope_note"] == SCOPE_NOTE


@pytest.mark.asyncio
async def test_scoped_pasted_policies_require_thread_id():
    client = _FakeDocClient(hits=[])
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Vendor shall indemnify Customer against third-party claims."
    response = await agent.execute(
        AgentRequest(
            query="Does indemnity match policy?",
            contract_text=quote,
            policies=[PolicyInput(title="P", text="Vendors shall indemnify for negligence.")],
            context={"contract_quote": quote},
            # no thread_id
        )
    )
    assert response.success is False
    assert response.artifacts["error_code"] == "SCOPED_INGEST_FAILED"
    assert response.artifacts["scoped_check"]["not_found_reason"] == (
        "thread_id_required_for_pasted_policies"
    )
    assert client.search_calls == 0


@pytest.mark.asyncio
async def test_scoped_pasted_cleanup_on_zero_hits(monkeypatch):
    client = _FakeDocClient(hits=[])
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Customer shall pay within forty-five (45) days."

    async def _fake_ingest(**kwargs):
        return AdhocIngestResult(
            policy_document_ids=[str(uuid4())],
            policy_refs=["adhoc-policy-x"],
            policies=[{"title": "P", "text": "net 30"}],
        )

    async def _fake_cleanup(**kwargs):
        client.deleted_refs.extend(kwargs.get("policy_refs") or [])
        return {"deleted": list(kwargs.get("policy_refs") or []), "failed": []}

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.scoped_review_agent.ingest_adhoc_policies",
        _fake_ingest,
    )
    monkeypatch.setattr(
        "legal_ai_platform.services.adhoc_policy_cleanup.cleanup_adhoc_policies",
        _fake_cleanup,
    )

    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policies=[PolicyInput(title="P", text="net thirty days")],
            context={"contract_quote": quote},
            thread_id="scoped-cleanup-1",
            persist=False,
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["policy_source"] == "pasted"
    assert sc["verdict"] == "insufficient_policy_evidence"
    assert sc["cleanup"] is not None
    assert client.deleted_refs == ["adhoc-policy-x"]


@pytest.mark.asyncio
async def test_scoped_no_contract_text():
    client = _FakeDocClient()
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    response = await agent.execute(AgentRequest(query="check payment"))
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "clause_not_found"
    assert sc["not_found_reason"] == "no_contract"
    assert sc["scope_note"] == SCOPE_NOTE


@pytest.mark.asyncio
async def test_scoped_locate_llm_path():
    policy_text = "Liability caps shall be no less than twelve (12) months of fees."
    quote = "aggregate liability shall not exceed fees paid in three (3) months"
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        locate_llm=FixedScopedLocateLLM(
            ScopedLocateResult(
                found=True,
                contract_quote=quote,
                section_id="7.1",
                section_title="Limitation",
                confidence=0.9,
                not_found_reason=None,
                summary="Found liability cap.",
            )
        ),
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="3-month cap is below 12-month policy minimum.",
                policy_quotes=["no less than twelve (12) months of fees"],
                confidence=0.91,
            )
        ),
    )
    contract = f"7. LIMITATION\nNeither party's {quote}.\n"
    response = await agent.execute(
        AgentRequest(
            query="Does the liability cap match policy?",
            contract_text=contract,
            policy_document_ids=[str(uuid4())],
            thread_id="scoped-locate-1",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["found_clause"] is True
    assert sc["verdict"] == "gap"
    assert sc["section_id"] == "7.1"


@pytest.mark.asyncio
async def test_gap_ungrounded_forced_insufficient():
    policy_text = "Standard payment terms shall be net thirty (30) days."
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="Looks like a gap.",
                policy_quotes=["not actually in the hit text"],
                confidence=0.8,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-gap-ungrounded",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "insufficient_policy_evidence"
    assert sc["compliant"] is False
    assert sc["policy_quotes"] == []


@pytest.mark.asyncio
async def test_conflict_ungrounded_forced_insufficient():
    result = _finalize_compare(
        ScopedCompareResult(
            verdict="conflict",
            compliant=False,
            summary="Conflicts.",
            policy_quotes=[],
            confidence=0.7,
        ),
        grounded_quotes=[],
    )
    assert result[0] == "insufficient_policy_evidence"
    assert result[1] is False


@pytest.mark.asyncio
async def test_all_invalid_policy_ids_no_search():
    client = _FakeDocClient(hits=[_hit("net 30")])
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=["not-a-uuid", "also-bad"],
            context={"contract_quote": quote},
            thread_id="scoped-bad-ids",
        )
    )
    assert client.search_calls == 0
    sc = response.artifacts["scoped_check"]
    assert sc["not_found_reason"] == "invalid_policy_document_ids"
    assert sc["verdict"] == "insufficient_policy_evidence"
    assert any("ignored_invalid_policy_document_ids" in w for w in sc["warnings"])


@pytest.mark.asyncio
async def test_mixed_invalid_policy_ids_warns_and_searches():
    client = _FakeDocClient(hits=[])
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Customer shall pay within forty-five (45) days."
    good = str(uuid4())
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=[good, "bad-id"],
            context={"contract_quote": quote},
            thread_id="scoped-mixed-ids",
        )
    )
    assert client.search_calls == 1
    assert client.fts_calls == 1
    assert client.last_search is not None
    assert len(client.last_search.document_ids or []) == 1
    sc = response.artifacts["scoped_check"]
    assert any("ignored_invalid_policy_document_ids" in w for w in sc["warnings"])
    assert sc["not_found_reason"] == "zero_policy_hits"
    assert sc["outcome"] == "insufficient_policy_evidence"


@pytest.mark.asyncio
async def test_indexed_zero_hits_message():
    client = _FakeDocClient(hits=[])
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            context={"contract_quote": quote},
            thread_id="scoped-indexed-zero",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["policy_source"] == "indexed"
    assert sc["not_found_reason"] == "no_indexed_policies_or_no_hits"
    assert sc["summary"] == INDEXED_ZERO_HITS_SUMMARY
    assert sc["outcome"] == "insufficient_policy_evidence"
    assert client.search_calls == 1
    assert client.fts_calls == 1
    assert sc["retrieval_path"] == "fts_fallback"


@pytest.mark.asyncio
async def test_compare_uses_full_hit_text_beyond_preview():
    marker = "UNIQUE_POLICY_RULE_AFTER_PREVIEW_BOUNDARY_XYZ"
    # Build text where marker starts after HIT_PREVIEW_MAX
    policy_text = ("A" * HIT_PREVIEW_MAX) + marker + " end."
    assert marker not in policy_text[:HIT_PREVIEW_MAX]
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="Gap vs late rule.",
                policy_quotes=[marker],
                confidence=0.9,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-long-hit",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "gap"
    assert sc["policy_quotes"] == [marker]
    assert len(sc["policy_hits"][0]["quote"]) <= HIT_PREVIEW_MAX
    assert marker not in sc["policy_hits"][0]["quote"]
    assert sc["outcome"] == "completed"


def test_policy_query_truncates_quote():
    long_quote = "WORD " * 200
    q = _build_policy_query("Does payment match policy?", long_quote, quote_query_chars=300)
    assert "Does payment match policy?" in q
    assert len(q) <= 2000
    # Quote contribution capped (~300 chars of collapsed quote)
    assert q.index("Does payment") == 0
    quote_part = q[len("Does payment match policy?") :].strip()
    assert len(quote_part) <= 300


def test_score_filter_drops_weak_relative():
    hits = [
        {"score": 1.0, "text": "strong"},
        {"score": 0.1, "text": "weak"},
    ]
    kept, meta = _filter_hits_by_score(hits, ratio=0.5, abs_min=0.05)
    assert len(kept) == 1
    assert kept[0]["text"] == "strong"
    assert meta is not None
    assert meta["dropped"] == 1
    assert meta["threshold"] == 0.5


def test_score_filter_disabled_ratio_zero():
    hits = [{"score": 1.0}, {"score": 0.01}]
    kept, meta = _filter_hits_by_score(hits, ratio=0.0, abs_min=0.05)
    assert len(kept) == 2
    assert meta is not None
    assert meta["enabled"] is False


@pytest.mark.asyncio
async def test_score_filter_all_dropped_zero_hits():
    # Single hit below abs floor → all dropped → insufficient (no compare)
    client = _FakeDocClient(hits=[_hit("only hit", score=0.02)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        min_score_ratio=0.5,
        min_score_abs=0.05,  # 0.02 < 0.05 → all dropped
        fts_fallback_enabled=False,
    )
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-score-drop",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "insufficient_policy_evidence"
    assert sc["outcome"] == "insufficient_policy_evidence"
    assert sc["score_filter"]["kept"] == 0
    assert client.fts_calls == 0


@pytest.mark.asyncio
async def test_fts_fallback_when_vector_empty():
    fts_text = "Standard payment terms shall be net thirty (30) days from invoice."
    client = _FakeDocClient(hits=[], fts_hits=[_hit(fts_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        fts_fallback_enabled=True,
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="45 vs 30.",
                policy_quotes=["net thirty (30) days from invoice"],
                confidence=0.9,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-fts",
        )
    )
    assert client.search_calls == 1
    assert client.fts_calls == 1
    sc = response.artifacts["scoped_check"]
    assert sc["retrieval_path"] == "fts_fallback"
    assert sc["verdict"] == "gap"
    assert sc["outcome"] == "completed"


@pytest.mark.asyncio
async def test_fts_not_called_when_vector_hits():
    client = _FakeDocClient(hits=[_hit("net thirty (30) days")])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        fts_fallback_enabled=True,
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="gap",
                policy_quotes=["net thirty (30) days"],
                confidence=0.8,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days."
    await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-no-fts",
        )
    )
    assert client.search_calls == 1
    assert client.fts_calls == 0


@pytest.mark.asyncio
async def test_outcome_clause_not_found():
    client = _FakeDocClient()
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    response = await agent.execute(AgentRequest(query="check"))
    sc = response.artifacts["scoped_check"]
    assert sc["outcome"] == "clause_not_found"
    assert response.success is True


@pytest.mark.asyncio
async def test_outcome_error_on_paste_without_thread():
    client = _FakeDocClient()
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Vendor shall indemnify Customer."
    response = await agent.execute(
        AgentRequest(
            query="Does indemnity match policy?",
            contract_text=quote,
            policies=[PolicyInput(title="P", text="indemnify for negligence")],
            context={"contract_quote": quote},
        )
    )
    assert response.success is False
    assert response.artifacts["scoped_check"]["outcome"] == "error"


# --- Prompt polish (PP-1 / PP-2 / PP-3) ---


def test_locate_prompt_has_disambiguation_rules():
    from legal_ai_platform.agents.review.scoped_prompts import SCOPED_LOCATE_SYSTEM_PROMPT

    text = SCOPED_LOCATE_SYSTEM_PROMPT
    assert "ambiguous_clause" in text
    assert "obligation a policy would typically regulate" in text
    assert "operative sentence" in text


def test_compare_prompt_requires_hit_citation():
    from legal_ai_platform.agents.review.scoped_prompts import (
        SCOPED_COMPARE_SYSTEM_PROMPT,
        build_scoped_compare_user_prompt,
    )

    assert "Hit 2" in SCOPED_COMPARE_SYSTEM_PROMPT or "Hit N" in SCOPED_COMPARE_SYSTEM_PROMPT
    assert "supporting hit" in SCOPED_COMPARE_SYSTEM_PROMPT.casefold() or "Hit 2:" in SCOPED_COMPARE_SYSTEM_PROMPT
    user = build_scoped_compare_user_prompt(
        query="q",
        contract_quote="clause",
        policy_hits_text="[Hit 1] x",
    )
    assert "Hit 1, Hit 2" in user


def test_compare_prompt_off_topic_insufficient():
    from legal_ai_platform.agents.review.scoped_prompts import SCOPED_COMPARE_SYSTEM_PROMPT

    text = SCOPED_COMPARE_SYSTEM_PROMPT.casefold()
    assert "off-topic" in text
    assert "insufficient_policy_evidence" in text


def test_parse_supporting_hit_indices_optional():
    from legal_ai_platform.agents.review.scoped_compare_llm import (
        normalize_supporting_hit_indices,
        parse_scoped_compare_json,
    )

    assert normalize_supporting_hit_indices(None) == []
    assert normalize_supporting_hit_indices("nope") == []
    assert normalize_supporting_hit_indices([2, 2, 1], hit_count=3) == [2, 1]
    assert normalize_supporting_hit_indices([2, 99], hit_count=2) == [2]
    assert normalize_supporting_hit_indices([0, -1, "x", 1.0]) == [1]

    missing = parse_scoped_compare_json(
        '{"verdict":"gap","compliant":false,"summary":"Hit 1: gap.","policy_quotes":["net 30"],"confidence":0.8}'
    )
    assert missing.supporting_hit_indices == []
    assert missing.verdict == "gap"

    with_idx = parse_scoped_compare_json(
        '{"verdict":"gap","compliant":false,"summary":"Hit 2: gap.","policy_quotes":["net 30"],'
        '"supporting_hit_indices":[2,99],"confidence":0.8}'
    )
    # Parse does not know hit_count; agent clamps later
    assert with_idx.supporting_hit_indices == [2, 99]
    assert normalize_supporting_hit_indices(with_idx.supporting_hit_indices, hit_count=2) == [2]


@pytest.mark.asyncio
async def test_supporting_hit_indices_in_artifact_clamped():
    policy_text = "Standard payment terms shall be net thirty (30) days from invoice receipt."
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="Hit 2: contract allows 45 days; policy requires net 30.",
                policy_quotes=["net thirty (30) days from invoice receipt"],
                supporting_hit_indices=[2, 99],  # only 1 hit → both dropped / clamped
                confidence=0.88,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days of receipt."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match our policy?",
            contract_text=f"2.1 {quote}",
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-hit-idx",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "gap"
    assert sc["supporting_hit_indices"] == []  # 2 and 99 out of range for 1 hit
    assert sc["outcome"] == "completed"


@pytest.mark.asyncio
async def test_supporting_hit_indices_kept_when_valid():
    policy_text = "Standard payment terms shall be net thirty (30) days from invoice receipt."
    client = _FakeDocClient(hits=[_hit(policy_text)])
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="Hit 1: 45 vs net 30.",
                policy_quotes=["net thirty (30) days from invoice receipt"],
                supporting_hit_indices=[1],
                confidence=0.9,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days of receipt."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match our policy?",
            contract_text=f"2.1 {quote}",
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-hit-idx-ok",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["supporting_hit_indices"] == [1]
    assert sc["verdict"] == "gap"


# --- P2: quote-window, locate history, explicit reuse ---


def test_window_around_user_quote():
    from legal_ai_platform.agents.review.scoped_truncate import window_contract_text

    quote = "LATE_CLAUSE_UNIQUE_XYZ shall pay within ninety days."
    # Put quote after a large head so head-truncate would miss it
    text = ("HEAD " * 5000) + "\n" + quote + "\n" + ("TAIL " * 100)
    assert len(text) > 2000
    kept, meta = window_contract_text(
        text,
        2000,
        contract_quote=quote,
        query="payment terms",
    )
    assert meta["applied"] is True
    assert meta["mode"] == "quote_window"
    assert quote in kept
    assert meta["window_start"] > 0


def test_window_falls_back_to_head():
    from legal_ai_platform.agents.review.scoped_truncate import window_contract_text

    text = "AAAA" * 1000  # 4000 chars, no useful anchors
    kept, meta = window_contract_text(text, 500, query="zzzz not present")
    assert meta["applied"] is True
    assert meta["mode"] == "head"
    assert kept == text[:500]
    assert meta["window_start"] == 0


@pytest.mark.asyncio
async def test_user_quote_verified_on_full_text():
    """Late quote past max_chars still works when user provides contract_quote."""
    quote = "Customer shall pay within ninety (90) days of UNIQUE_LATE_MARKER."
    long_contract = ("PADDING " * 2000) + quote
    max_chars = 500
    assert len(long_contract) > max_chars
    # Head alone would not contain quote
    assert quote not in long_contract[:max_chars]

    policy_text = "Payment terms shall be net thirty (30) days."
    client = _FakeDocClient(hits=[_hit(policy_text)])
    locate = FixedScopedLocateLLM(
        ScopedLocateResult(
            found=True,
            contract_quote="should not be used",
            section_id=None,
            section_title=None,
            confidence=1.0,
            not_found_reason=None,
            summary="unused",
        )
    )
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        max_contract_chars=max_chars,
        locate_llm=locate,
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="90 vs 30.",
                policy_quotes=["net thirty (30) days"],
                confidence=0.9,
            )
        ),
    )
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=long_contract,
            policy_document_ids=[str(uuid4())],
            context={"contract_quote": quote},
            thread_id="scoped-late-quote",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "gap"
    assert sc["contract_quote"] == quote
    assert sc["truncation"]["mode"] == "quote_window"
    assert sc["outcome"] == "completed"
    # Locate LLM skipped because user quote was provided
    assert locate.last_contract_text is None


@pytest.mark.asyncio
async def test_locate_receives_history():
    quote = "Vendor shall indemnify Customer against third-party IP claims."
    client = _FakeDocClient(hits=[_hit("Vendors shall indemnify for IP claims.")])
    locate = FixedScopedLocateLLM(
        ScopedLocateResult(
            found=True,
            contract_quote=quote,
            section_id="8.1",
            section_title="Indemnity",
            confidence=0.9,
            not_found_reason=None,
            summary="Found indemnity.",
        )
    )
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        locate_llm=locate,
        history_turns=5,
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="compliant",
                compliant=True,
                summary="Matches.",
                policy_quotes=["indemnify for IP claims"],
                confidence=0.85,
            )
        ),
    )
    response = await agent.execute(
        AgentRequest(
            query="now check the indemnity clause",
            contract_text=f"8. INDEMNITY\n{quote}\n",
            policy_document_ids=[str(uuid4())],
            context={
                "session": {
                    "transcript_recent": [
                        {"role": "user", "content": "check payment terms"},
                        {"role": "assistant", "content": "payment looks like a gap"},
                    ]
                }
            },
            thread_id="scoped-hist",
        )
    )
    assert locate.last_history_text is not None
    assert "check payment terms" in locate.last_history_text
    assert response.artifacts["scoped_check"]["verdict"] == "compliant"


@pytest.mark.asyncio
async def test_history_does_not_bypass_quote_ok():
    client = _FakeDocClient(hits=[_hit("net thirty")])
    locate = FixedScopedLocateLLM(
        ScopedLocateResult(
            found=True,
            contract_quote="invented quote not in contract at all",
            section_id=None,
            section_title=None,
            confidence=0.9,
            not_found_reason=None,
            summary="hallucinated",
        )
    )
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        locate_llm=locate,
    )
    response = await agent.execute(
        AgentRequest(
            query="check indemnity",
            contract_text="Payment is due in thirty days.",
            policy_document_ids=[str(uuid4())],
            context={
                "session": {
                    "transcript_recent": [
                        {"role": "user", "content": "look at indemnity"},
                    ]
                }
            },
            thread_id="scoped-hist-ground",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "clause_not_found"
    assert sc["outcome"] == "clause_not_found"
    assert client.search_calls == 0


@pytest.mark.asyncio
async def test_reuse_skips_ingest(monkeypatch):
    policy_text = "Standard payment terms shall be net thirty (30) days from invoice."
    doc_id = str(uuid4())
    client = _FakeDocClient(hits=[_hit(policy_text)])
    ingest_calls = {"n": 0}

    async def _fake_ingest(**kwargs):
        ingest_calls["n"] += 1
        raise AssertionError("ingest should be skipped on reuse")

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.scoped_review_agent.ingest_adhoc_policies",
        _fake_ingest,
    )
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="45 vs 30.",
                policy_quotes=["net thirty (30) days from invoice"],
                confidence=0.9,
            )
        ),
    )
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            context={
                "contract_quote": quote,
                "adhoc_run_key": "prior-run-key-abc",
                "adhoc_reuse_ingest": True,
                "adhoc_policy_document_ids": [doc_id],
                "adhoc_policy_refs": ["adhoc-policy-prior-run-key-abc-1"],
            },
            thread_id="scoped-reuse",
            persist=False,
        )
    )
    assert ingest_calls["n"] == 0
    assert client.search_calls == 1
    assert client.deleted_refs == []  # reuse path never cleans up
    sc = response.artifacts["scoped_check"]
    assert sc["ingest"]["reused"] is True
    assert sc["policy_source"] == "pasted"
    assert sc["verdict"] == "gap"
    assert sc["cleanup"] is None


@pytest.mark.asyncio
async def test_reuse_without_ids_errors():
    client = _FakeDocClient()
    agent = ScopedReviewAgent(document_client=client)  # type: ignore[arg-type]
    quote = "Customer shall pay within forty-five (45) days."
    response = await agent.execute(
        AgentRequest(
            query="Does payment match policy?",
            contract_text=quote,
            context={
                "contract_quote": quote,
                "adhoc_run_key": "prior-run-key",
                "adhoc_reuse_ingest": True,
                # missing adhoc_policy_document_ids
            },
            thread_id="scoped-reuse-bad",
        )
    )
    assert response.success is False
    sc = response.artifacts["scoped_check"]
    assert sc["outcome"] == "error"
    assert sc["not_found_reason"] == "reuse_missing_policy_ids"
    assert client.search_calls == 0


@pytest.mark.asyncio
async def test_outcome_unchanged_on_window_miss():
    """No anchors + locate fails on head window → clause_not_found / possibly_truncated."""
    client = _FakeDocClient()
    locate = FixedScopedLocateLLM(
        ScopedLocateResult(
            found=False,
            contract_quote="",
            section_id=None,
            section_title=None,
            confidence=0.0,
            not_found_reason="clause_not_found",
            summary="Nothing relevant in the provided window.",
        )
    )
    agent = ScopedReviewAgent(
        document_client=client,  # type: ignore[arg-type]
        max_contract_chars=200,
        locate_llm=locate,
    )
    long_text = "AAAA " * 200  # no useful query tokens
    response = await agent.execute(
        AgentRequest(
            query="zzzz",
            contract_text=long_text,
            policy_document_ids=[str(uuid4())],
            thread_id="scoped-window-miss",
        )
    )
    sc = response.artifacts["scoped_check"]
    assert sc["verdict"] == "clause_not_found"
    assert sc["outcome"] == "clause_not_found"
    assert sc["not_found_reason"] == "possibly_truncated"
    assert sc["truncation"]["applied"] is True
    assert client.search_calls == 0


def test_grounding_fallback_for_explicit_policy_ids():
    from legal_ai_platform.agents.review.scoped_review_agent import (
        _finalize_compare,
        _ground_policy_quotes,
    )

    quotes = ["Strict confidentiality rule for WmD partner disclosures"]
    hit_texts = ["Different exact phrasing in chunk text"]

    # General indexed search: strict grounding enforced -> empty quotes
    grounded_indexed = _ground_policy_quotes(quotes, hit_texts, policy_source="indexed")
    assert grounded_indexed == []

    # Explicit policy selection (policy_ids): fallback allowed -> quotes preserved
    grounded_explicit = _ground_policy_quotes(quotes, hit_texts, policy_source="policy_ids")
    assert grounded_explicit == quotes

