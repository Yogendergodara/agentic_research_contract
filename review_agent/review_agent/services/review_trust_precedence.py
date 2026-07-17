"""Locked precedence for response_usable and legacy success (Phase 2).

See REVIEW_LANE_FIX_PHASES.md §2 table.
"""


def compute_response_usable_case2(
    *,
    incomplete: bool,
    degraded: bool = False,  # documented: degraded alone does not block usable
) -> bool:
    _ = degraded
    return not incomplete


def compute_legacy_success_case2(
    *,
    response_usable: bool,
    strict: bool,
) -> bool:
    if strict:
        return response_usable
    return True


def compute_response_usable_case1(*, outcome: str) -> bool:
    return outcome != "error"


def compute_legacy_success_case1(*, response_usable: bool, strict: bool) -> bool:
    if strict:
        return response_usable
    return True


def compute_response_usable_case3(*, outcome: str) -> bool:
    """Case 3 scoped_check — valid scoped answers are usable; hard errors are not."""
    return outcome != "error"
