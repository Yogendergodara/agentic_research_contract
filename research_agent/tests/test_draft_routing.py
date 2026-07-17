"""Draft-vs-explain routing and deliverable validation."""

from __future__ import annotations

from research_agent.research_agent_normal import (
    _DRAFT_ANSWER_PROMPT,
    _intent_from_query,
    _output_contract_from_query,
    is_draft_request,
    validate_draft_deliverable,
)
from research_agent.retrieval_mode import resolve_retrieval_mode


class TestDraftIntent:
    def test_indemnity_clause_is_draft(self):
        q = "Draft an indemnification clause for a SaaS services agreement"
        assert is_draft_request(q)
        assert _intent_from_query(q) == "draft_clause"
        assert _output_contract_from_query(q)[0] == "draft_clause"

    def test_force_majeure_clause_is_draft(self):
        assert is_draft_request("Please draft a force majeure clause for Indian law")

    def test_dd_checklist_is_draft(self):
        q = "Prepare a due diligence checklist for acquiring a private limited company"
        assert is_draft_request(q)
        assert _intent_from_query(q) == "draft_checklist"
        assert _output_contract_from_query(q)[0] == "checklist"

    def test_explain_is_not_draft(self):
        assert not is_draft_request("Explain the doctrine of force majeure under Indian law")


class TestDraftDeliverableValidation:
    def test_memo_without_clause_fails(self):
        query = "Draft an indemnification clause"
        memo = (
            "## Direct Answer\nIndemnity allocates risk between parties.\n"
            "## Next Steps\n1. Consult a lawyer\n2. Negotiate caps\n"
        )
        assert not validate_draft_deliverable(query, memo)

    def test_clause_text_passes(self):
        query = "Draft an indemnification clause"
        clause = (
            'Indemnification. Party A shall indemnify and hold harmless Party B from '
            "and against any losses arising out of Party A's breach of this Agreement.\n\n"
            "This is AI-assisted legal research — consult a qualified Indian lawyer."
        )
        assert validate_draft_deliverable(query, clause)

    def test_checklist_needs_enough_items(self):
        query = "due diligence checklist for M&A"
        short = "1. Check incorporations\n2. Review contracts\n"
        assert not validate_draft_deliverable(query, short)
        long = "\n".join(f"{i}. Diligence item {i} — verify records" for i in range(1, 9))
        assert validate_draft_deliverable(query, long)


class TestDraftRetrievalMode:
    def test_draft_clause_floors_to_mode2(self):
        mode = resolve_retrieval_mode(
            "RETRIEVAL_MODE: 1",
            "Draft an indemnification clause for a SaaS MSA",
        )
        assert mode >= 2

    def test_draft_prompt_forbids_memo_sections(self):
        assert "FORBIDDEN" in _DRAFT_ANSWER_PROMPT
        assert "Next Steps" in _DRAFT_ANSWER_PROMPT
        assert "shall" in _DRAFT_ANSWER_PROMPT.lower()
