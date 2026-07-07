"""Tests for trusted/restricted domain policy."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from deep_research_from_scratch.domain_policy import (
    RESTRICTED_DOMAINS,
    TRUSTED_DOMAINS,
    domain_policy_tier,
    is_official_fallback_domain,
    is_restricted_domain,
    is_table_of_authorities_exclusion,
    is_trusted_domain,
    official_fallback_site_queries,
    policy_rank_priority,
    primary_trusted_site_queries,
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://indiankanoon.org/doc/1/", "trusted"),
        ("https://livelaw.in/news/case", "trusted"),
        ("https://www.barandbench.com/article", "trusted"),
        ("https://delhihighcourt.nic.in/order", "trusted"),
        ("https://www.reddit.com/r/legaladvice", "restricted"),
        ("https://www.quora.com/What-is-bail", "restricted"),
        ("https://lawrato.com/divorce", "restricted"),
        ("https://lawyersclubindia.com/forum", "restricted"),
    ],
)
def test_domain_policy_tier(url: str, expected: str) -> None:
    assert domain_policy_tier(url) == expected


def test_trusted_ranked_above_other() -> None:
    assert policy_rank_priority("https://livelaw.in/x") > policy_rank_priority(
        "https://example.com/x"
    )
    assert policy_rank_priority("https://example.com/x") > policy_rank_priority(
        "https://reddit.com/x"
    )


def test_official_fallback_gov_nic() -> None:
    assert is_official_fallback_domain("https://unknowncourt.gov.in/page")
    assert not is_official_fallback_domain("https://reddit.com/r/india")


def test_toa_exclusion_delegates_restricted() -> None:
    assert is_table_of_authorities_exclusion("https://lawrato.com/q")
    assert not is_table_of_authorities_exclusion("https://livelaw.in/news")


def test_primary_trusted_site_queries_use_site_prefix() -> None:
    queries = primary_trusted_site_queries("murder BNS")
    assert queries
    assert all(q.lower().startswith("site:") for q in queries)


def test_official_fallback_queries_are_site_restricted() -> None:
    queries = official_fallback_site_queries("attachment order")
    assert queries
    assert all("site:" in q for q in queries)


def _load_literal_assignments(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == name and node.value is not None:
                return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {path}")


def test_agent_mcp_domain_policy_parity() -> None:
    """Agent and MCP domain_policy modules must expose identical domain sets."""
    repo_root = Path(__file__).resolve().parents[2]
    agent_path = (
        repo_root
        / "Legal_Ai_Research_Agent"
        / "src"
        / "deep_research_from_scratch"
        / "domain_policy.py"
    )
    mcp_path = repo_root / "Legal ai" / "mcp" / "retrieval_server" / "domain_policy.py"

    tier_names = (
        "TIER0_OFFICIAL_DOMAINS",
        "TIER1_TRUSTED_PUBLISHER_DOMAINS",
        "TIER2_TRUSTED_DATABASE_DOMAINS",
        "OFFICIAL_FALLBACK_HC_DOMAINS",
    )
    for name in tier_names:
        assert _load_literal_assignments(agent_path, name) == _load_literal_assignments(
            mcp_path, name
        ), name

    for domain in (
        "reddit.com",
        "quora.com",
        "lawrato.com",
        "lawyersclubindia.com",
        "wikipedia.org",
    ):
        assert domain in RESTRICTED_DOMAINS
    assert is_trusted_domain("https://scconline.com/case/1")
    assert "scconline.com" in TRUSTED_DOMAINS
