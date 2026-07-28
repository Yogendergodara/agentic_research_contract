"""Unit tests for H2-M2/M3 review dump summarizer (no DB)."""

from __future__ import annotations

import json
from pathlib import Path

from document_core.services.index_health_probes import summarize_review_compliance_stats


def test_summarize_review_compliance_stats(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text(
        json.dumps(
            {
                "compliance_stats": {
                    "routing_catalog_search_cap_hit": 2,
                    "routing_catalog_search_cap_truncated_obligations": 1,
                    "fenced_catalog_miss": 3,
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "b.json").write_text(
        json.dumps({"compliance_stats": {"routing_catalog_search_cap_hit": 0}}),
        encoding="utf-8",
    )
    report = summarize_review_compliance_stats(tmp_path)
    assert report["h2_m2"]["routing_catalog_search_cap_hit"] == 2
    assert report["h2_m2"]["verdict"] == "cap_hit_observed"
    assert report["h2_m3"]["fenced_catalog_miss"] == 3
    assert report["h2_m3"]["verdict"] == "fenced_miss_observed"


def test_summarize_ok_when_zero(tmp_path: Path) -> None:
    (tmp_path / "ok.json").write_text(
        json.dumps(
            {
                "compliance_stats": {
                    "routing_catalog_search_cap_hit": 0,
                    "fenced_catalog_miss": 0,
                }
            }
        ),
        encoding="utf-8",
    )
    report = summarize_review_compliance_stats(tmp_path)
    assert report["h2_m2"]["verdict"] == "ok"
    assert report["h2_m3"]["verdict"] == "ok"
