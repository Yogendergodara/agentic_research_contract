"""VRA-5: post-extract obligation span deduplication."""

from __future__ import annotations

from review_agent.schemas.obligation import ContractObligation
from review_agent.services.obligation_dedupe import (
    dedupe_obligations_by_span,
    obligation_has_substantive_duties,
)


def _obligation(
    *,
    obligation_id: str,
    section_id: str = "2",
    text: str,
    is_boilerplate: bool = False,
    extract_source: str = "llm",
) -> ContractObligation:
    return ContractObligation(
        obligation_id=obligation_id,
        section_id=section_id,
        text=text,
        is_boilerplate=is_boilerplate,
        extract_source=extract_source,  # type: ignore[arg-type]
    )


def test_dedupe_removes_overlapping_text_in_same_section() -> None:
    quote = "Vendor shall provide support services consistent with the SLA."
    obligations = [
        _obligation(obligation_id="o1", text=quote),
        _obligation(obligation_id="o2", text=quote),
    ]
    kept, removed = dedupe_obligations_by_span(obligations)
    assert removed == 1
    assert len(kept) == 1
    assert kept[0].obligation_id == "o1"


def test_dedupe_drops_boilerplate_when_substantive_exists() -> None:
    obligations = [
        _obligation(
            obligation_id="o1",
            text="Vendor shall indemnify Customer for third-party claims arising from breach.",
        ),
        _obligation(
            obligation_id="o2",
            text="Governing law clause.",
            is_boilerplate=True,
        ),
    ]
    kept, removed = dedupe_obligations_by_span(obligations)
    assert removed == 1
    assert len(kept) == 1
    assert not kept[0].is_boilerplate


def test_dedupe_keeps_distinct_obligations_in_same_section() -> None:
    obligations = [
        _obligation(
            obligation_id="o1",
            text="Vendor shall provide twenty-four by seven support coverage.",
        ),
        _obligation(
            obligation_id="o2",
            text="Customer must pay all undisputed invoices within thirty days.",
        ),
    ]
    kept, removed = dedupe_obligations_by_span(obligations)
    assert removed == 0
    assert len(kept) == 2


def test_obligation_has_substantive_duties() -> None:
    assert obligation_has_substantive_duties(
        "This Agreement shall be governed by Wyoming law without regard to conflicts."
    )
    assert not obligation_has_substantive_duties("Governing law.")
