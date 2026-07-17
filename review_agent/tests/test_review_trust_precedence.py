"""Phase 2 precedence table tests."""

from review_agent.services.review_trust_precedence import (
    compute_legacy_success_case1,
    compute_legacy_success_case2,
    compute_response_usable_case1,
    compute_response_usable_case2,
)


def test_healthy_full_review_precedence():
    assert compute_response_usable_case2(incomplete=False, degraded=False) is True
    assert compute_legacy_success_case2(response_usable=True, strict=True) is True
    assert compute_legacy_success_case2(response_usable=True, strict=False) is True


def test_fail_open_incomplete_precedence():
    assert compute_response_usable_case2(incomplete=True, degraded=False) is False
    assert compute_legacy_success_case2(response_usable=False, strict=True) is False
    assert compute_legacy_success_case2(response_usable=False, strict=False) is True


def test_degraded_only_still_usable():
    assert compute_response_usable_case2(incomplete=False, degraded=True) is True
    assert compute_legacy_success_case2(response_usable=True, strict=True) is True


def test_case1_answered_precedence():
    assert compute_response_usable_case1(outcome="answered") is True
    assert compute_legacy_success_case1(response_usable=True, strict=True) is True


def test_case1_not_found_precedence():
    assert compute_response_usable_case1(outcome="not_found") is True
    assert compute_legacy_success_case1(response_usable=True, strict=True) is True


def test_case1_error_precedence_strict_on():
    assert compute_response_usable_case1(outcome="error") is False
    assert compute_legacy_success_case1(response_usable=False, strict=True) is False


def test_case1_error_precedence_strict_off_legacy():
    assert compute_legacy_success_case1(response_usable=False, strict=False) is True


def test_case3_scoped_precedence():
    from review_agent.services.review_trust_precedence import compute_response_usable_case3

    assert compute_response_usable_case3(outcome="completed") is True
    assert compute_response_usable_case3(outcome="clause_not_found") is True
    assert compute_response_usable_case3(outcome="error") is False
