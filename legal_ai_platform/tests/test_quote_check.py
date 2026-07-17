"""Unit tests for Case 1 quote grounding helpers."""

from legal_ai_platform.agents.contracts.quote_check import (
    coerce_question_type,
    needs_quote,
    quote_ok,
    truncate_contract_text,
)


def test_quote_ok_normalized_substring():
    contract = "The total liability shall not exceed twelve (12) months."
    quote = "the total liability shall not exceed twelve (12) months."
    assert quote_ok(quote, contract) is True


def test_quote_ok_smart_quotes():
    contract = 'Party says "hello" here.'
    quote = "Party says \u201chello\u201d here."
    assert quote_ok(quote, contract) is True


def test_quote_ok_rejects_paraphrase():
    contract = "Payment is due within thirty days."
    quote = "Payment must be made in 30 days."
    assert quote_ok(quote, contract) is False


def test_coerce_unknown_type_to_explain():
    assert coerce_question_type("other") == "explain"
    assert coerce_question_type("locate") == "locate"
    assert coerce_question_type("") == "explain"


def test_needs_quote_matrix():
    assert needs_quote("explain") is True
    assert needs_quote("summarize") is False


def test_truncate_from_end():
    text = "a" * 100
    kept, meta = truncate_contract_text(text, 40)
    assert len(kept) == 40
    assert meta["applied"] is True
    assert meta["kept_chars"] == 40
    assert meta["original_chars"] == 100
    assert kept == text[:40]
