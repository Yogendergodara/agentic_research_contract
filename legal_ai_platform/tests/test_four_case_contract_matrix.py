"""4 cases × 5 contracts — compact mocked matrix (no live LLM)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport, Severity
from legal_ai_platform.agents.contracts.contract_agent import ContractAgent
from legal_ai_platform.agents.contracts.qa_llm import ContractQaResult, FixedContractQaLLM
from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.agents.review.scoped_compare_llm import FixedScopedCompareLLM, ScopedCompareResult
from legal_ai_platform.agents.review.scoped_locate_llm import FixedScopedLocateLLM, ScopedLocateResult
from legal_ai_platform.agents.review.scoped_review_agent import ScopedReviewAgent
from legal_ai_platform.models.agent import AgentRequest, AgentResponse, PolicyInput
from legal_ai_platform.review_orch import FixedIntentLLM, ReviewRouter
from review_agent.reports.generator import render_markdown_report
from review_agent.schemas.review_artifact import CounselHighlightItem, ObligationSummaryItem, ReviewArtifact

_ROOT = Path(__file__).resolve().parents[2]
# Restructure: temp_java_sync/fixtures -> e2e_harness/fixtures;
# review/review_agent/tests -> top-level review_agent/tests.
_FIX = _ROOT / "e2e_harness" / "fixtures"
_ACME = _ROOT / "review_agent" / "tests" / "fixtures" / "acme_nda_contract.json"

_POLICY_SNIP = (
    "Indemnity: each party shall defend and indemnify the other against third-party claims "
    "arising from breach, subject to a liability cap of twelve months fees."
)


def _load_contracts() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    acme = json.loads(_ACME.read_text(encoding="utf-8"))
    acme_text = "\n\n".join(
        f"{s['section_id']} {s['title']}\n{s['text']}" for s in acme["sections"]
    )
    out.append(("acme_nda", acme_text))

    for name, rel in (
        ("wmd_nda", "wmd_nda_contract.txt"),
        ("atlassian_msa", "atlassian_customer_agreement.txt"),
        ("mutual_cda", "mutual_cda_subzero.txt"),
        ("vra_vsa", "vra/vendor_services_agreement.txt"),
    ):
        text = (_FIX / rel).read_text(encoding="utf-8")[:4000]
        out.append((name, text))
    return out


CONTRACTS = _load_contracts()
CONTRACT_IDS = [c[0] for c in CONTRACTS]


def _contract_text(contract_id: str) -> str:
    for cid, text in CONTRACTS:
        if cid == contract_id:
            return text
    raise KeyError(contract_id)


def _indemnity_snip(text: str) -> str:
    low = text.lower()
    for needle in ("indemnif", "indemnity", "hold harmless", "defend"):
        idx = low.find(needle)
        if idx >= 0:
            return text[max(0, idx - 20) : idx + 120].strip()
    return text[:140].strip()


class _StubReviewAgent:
    agent_type = "review"

    async def execute(self, request: AgentRequest) -> AgentResponse:
        report = ReviewReport(
            tenant_id=request.tenant_id or "demo",
            contract_document_id=uuid4(),
            contract_title=request.context.get("contract_label", "Contract"),
            findings=[
                ComplianceFinding(
                    finding_id="f1",
                    dimension_id="7:x",
                    dimension_label="Indemnity",
                    status=ComplianceStatus.NON_COMPLIANT,
                    severity=Severity.IMPORTANT,
                    contract_section_id="7",
                    rationale="Policy mismatch on indemnity scope.",
                    contract_quote=_indemnity_snip(request.contract_text or ""),
                )
            ],
            summary_markdown="# Compliance Review",
            metadata={
                "artifact": {
                    "obligations_summary": [
                        {
                            "obligation_id": "7-o0",
                            "section_id": "7",
                            "text": _indemnity_snip(request.contract_text or ""),
                            "obligation_type": "indemnity",
                        }
                    ],
                    "obligations_status": "ok",
                    "obligations_truncated": False,
                    "counsel_highlights": [
                        {
                            "highlight_id": "ch-1",
                            "section_id": "7",
                            "topic": "Indemnity",
                            "contract_quote": _indemnity_snip(request.contract_text or "")[:80],
                            "why_it_matters": "Worth manual read.",
                            "suggestion": "Check caps and carve-outs.",
                            "severity": "important",
                            "grounded": True,
                        }
                    ],
                    "counsel_highlights_status": "ok",
                }
            },
        )
        audit = report.metadata["artifact"]
        return AgentResponse(
            agent="review",
            task_type="review",
            output=report.summary_markdown,
            success=True,
            artifacts={
                "report": report.model_dump(mode="json"),
                "obligations_summary": audit["obligations_summary"],
                "obligations_status": "ok",
                "counsel_highlights": audit["counsel_highlights"],
                "counsel_highlights_status": "ok",
            },
        )


class _FakeDocClient:
    base_url = "http://test-document-mcp"

    async def health(self):
        return {"status": "ok", "db": "ok"}

    async def sync_policies(self, request, *, timeout=None):
        from document_core.schemas.policy_sync import (
            PolicySyncResult,
            SyncPoliciesPreflight,
            SyncPoliciesResponse,
        )

        return SyncPoliciesResponse(
            tenant_id=request.tenant_id,
            policies=[
                PolicySyncResult(
                    policy_ref=request.policies[0].policy_ref,
                    document_id=str(uuid4()),
                    title=request.policies[0].title,
                    parent_count=1,
                    structure_confidence="high",
                )
            ],
            preflight=SyncPoliciesPreflight(policies_synced=1, tombstoned_count=0),
        )

    async def delete_policy(self, *, tenant_id: str, external_ref: str):
        from document_core.schemas.registry import DeletePolicyResult

        return DeletePolicyResult(
            tenant_id=tenant_id,
            policy_ref=external_ref,
            document_id=uuid4(),
            index_status="deleted",
        )

    async def search_policy(self, request):
        from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit

        return [
            RetrievalHit(
                parent_chunk=IndexedChunk(
                    chunk_id="p1",
                    document_id=uuid4(),
                    tenant_id=request.tenant_id,
                    kind=DocumentKind.POLICY,
                    chunk_role=ChunkRole.PARENT,
                    section_id="1",
                    section_path="1",
                    title="Indemnity",
                    text=_POLICY_SNIP,
                ),
                score=0.92,
            )
        ]

    async def search_policy_fts(self, request):
        return await self.search_policy(request)


@pytest.mark.parametrize("contract_id", CONTRACT_IDS)
@pytest.mark.asyncio
async def test_case1_contract_qa_matrix(contract_id: str):
    text = _contract_text(contract_id)
    quote = _indemnity_snip(text)
    agent = ContractAgent(
        qa_llm=FixedContractQaLLM(
            ContractQaResult(
                question_type="locate",
                found=True,
                summary=f"Indemnity language located in {contract_id}.",
                section_id="7",
                section_title="Indemnity",
                contract_quote=quote[: min(len(quote), 100)],
                confidence=0.85,
                not_found_reason=None,
            )
        )
    )
    resp = await agent.execute(
        AgentRequest(
            query="What does the contract say about indemnity?",
            contract_text=text,
            context={"contract_label": contract_id},
        )
    )
    qa = resp.artifacts["contract_qa"]
    assert resp.success
    assert qa["outcome"] == "answered"
    assert qa["contract_quote"]
    assert "contract_qa" in resp.artifacts


@pytest.mark.parametrize("contract_id", CONTRACT_IDS)
@pytest.mark.asyncio
async def test_case2_policy_compare_format_matrix(contract_id: str):
    text = _contract_text(contract_id)
    router = ReviewRouter(
        case2_agent=_StubReviewAgent(),  # type: ignore[arg-type]
        intent_llm=FixedIntentLLM(mode="policy_compare"),
    )
    resp = await router.execute(
        AgentRequest(
            query="Review the whole contract against our indexed policies",
            contract_text=text,
            contract_document_id=str(uuid4()),
            policy_document_ids=[str(uuid4())],
            context={"contract_label": contract_id},
        )
    )
    assert resp.artifacts["review_mode"] == "policy_compare"
    report = ReviewReport.model_validate(resp.artifacts["report"])
    artifact = ReviewArtifact(
        run_id="m",
        tenant_id="demo",
        contract_document_id=str(uuid4()),
        contract_title=contract_id,
        obligations_summary=[
            ObligationSummaryItem(
                obligation_id="7-o0",
                section_id="7",
                text=_indemnity_snip(text)[:200],
            )
        ],
        obligations_status="ok",
        counsel_highlights=[
            CounselHighlightItem(
                highlight_id="ch-1",
                section_id="7",
                topic="Indemnity",
                contract_quote=_indemnity_snip(text)[:80],
                why_it_matters="Review suggested.",
                suggestion="Check carve-outs.",
                severity="important",
            )
        ],
        counsel_highlights_status="ok",
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "## Findings" in md
    assert "## Key contract obligations" in md
    assert "## Worth seeing" in md
    assert md.index("## Findings") < md.index("## Key contract obligations") < md.index("## Worth seeing")


@pytest.mark.parametrize("contract_id", CONTRACT_IDS)
@pytest.mark.asyncio
async def test_case3_scoped_check_matrix(contract_id: str):
    text = _contract_text(contract_id)
    quote = _indemnity_snip(text)
    agent = ScopedReviewAgent(
        document_client=_FakeDocClient(),  # type: ignore[arg-type]
        locate_llm=FixedScopedLocateLLM(
            ScopedLocateResult(
                found=True,
                contract_quote=quote[:120],
                section_id="7",
                section_title="Indemnity",
                confidence=0.9,
                not_found_reason=None,
                summary="Located indemnity clause.",
            )
        ),
        compare_llm=FixedScopedCompareLLM(
            ScopedCompareResult(
                verdict="gap",
                compliant=False,
                summary="Indemnity scope may not match policy.",
                policy_quotes=[_POLICY_SNIP[:120]],
                confidence=0.8,
            )
        ),
    )
    resp = await agent.execute(
        AgentRequest(
            query="Does this indemnity clause comply with the pasted policy?",
            contract_text=text,
            policies=[PolicyInput(title="Indemnity Policy", text=_POLICY_SNIP)],
            thread_id=f"t-{contract_id}",
            context={"contract_quote": quote[:120]},
        )
    )
    sc = resp.artifacts["scoped_check"]
    assert resp.success
    assert sc["verdict"] in (
        "gap",
        "conflict",
        "compliant",
        "insufficient_policy_evidence",
        "clause_not_found",
    )
    assert sc.get("contract_quote") or sc.get("policy_quotes")


@pytest.mark.parametrize("contract_id", CONTRACT_IDS)
@pytest.mark.asyncio
async def test_case4_adhoc_test_matrix(contract_id: str):
    text = _contract_text(contract_id)
    adhoc = AdhocTestAgent(
        review_agent=_StubReviewAgent(),  # type: ignore[arg-type]
        document_client=_FakeDocClient(),  # type: ignore[arg-type]
        health_gate_enabled=False,
    )
    resp = await adhoc.execute(
        AgentRequest(
            query="Test this draft against the pasted policies",
            tenant_id="demo",
            thread_id=f"adhoc-{contract_id}",
            contract_text=text,
            policies=[PolicyInput(title="Indemnity Policy", text=_POLICY_SNIP)],
            context={"contract_label": contract_id},
        )
    )
    assert resp.success
    assert resp.artifacts["adhoc_ingest"]["policy_document_ids"]
    assert len(resp.artifacts.get("obligations_summary") or []) >= 1
    assert len(resp.artifacts.get("counsel_highlights") or []) >= 1


def test_matrix_contract_count():
    assert len(CONTRACT_IDS) == 5
