"""Tests for TaskClassifier."""

from legal_ai_platform.orchestration.classifier import TaskClassifier


def test_default_is_research():
    classifier = TaskClassifier()
    assert classifier.classify("What is Section 420 IPC?") == "research"


def test_unknown_query_falls_back_to_research():
    classifier = TaskClassifier()
    assert classifier.classify("anything") == "research"


def test_contract_alias_normalizes_to_review():
    classifier = TaskClassifier()
    assert classifier.normalize_task_type("contract") == "review"
    assert classifier.normalize_task_type("compliance") == "review"


def test_review_keyword():
    classifier = TaskClassifier()
    assert classifier.classify("Review this NDA contract clause") == "review"


def test_redline_keyword_routes_to_review():
    classifier = TaskClassifier()
    assert classifier.classify("Please redline this MSA") == "review"


def test_compliance_check_routes_to_review():
    classifier = TaskClassifier()
    assert classifier.classify("Run a compliance check against our policy") == "review"


def test_sale_agreement_without_contract_is_research():
    """Regression: bare 'agreement' in a research question must not misroute to review."""
    classifier = TaskClassifier()
    assert (
        classifier.classify(
            "What is the current stamp duty rate for a sale agreement in Maharashtra?"
        )
        == "research"
    )


def test_nda_definition_question_without_contract_is_research():
    classifier = TaskClassifier()
    assert classifier.classify("What is the standard notice period in an NDA?") == "research"


def test_regulatory_question_without_contract_is_research():
    classifier = TaskClassifier()
    assert classifier.classify("What is the regulatory framework for FPI investment?") == "research"


def test_weak_review_noun_routes_to_review_when_contract_attached():
    classifier = TaskClassifier()
    assert (
        classifier.classify(
            "What about the indemnification clause?",
            context={"contract_document_id": "00000000-0000-4000-8000-000000000001"},
        )
        == "review"
    )


def test_review_from_context():
    classifier = TaskClassifier()
    assert (
        classifier.classify(
            "",
            context={
                "contract_document_id": "00000000-0000-4000-8000-000000000001",
                "policy_document_ids": ["00000000-0000-4000-8000-000000000002"],
            },
        )
        == "review"
    )


def test_drafting_keyword():
    classifier = TaskClassifier()
    assert classifier.classify("Draft a legal notice for breach") == "drafting"


def test_summary_keyword():
    classifier = TaskClassifier()
    assert classifier.classify("Summarize this judgment") == "summary"


def test_translation_keyword():
    classifier = TaskClassifier()
    assert classifier.classify("Translate this order to Hindi") == "translation"
