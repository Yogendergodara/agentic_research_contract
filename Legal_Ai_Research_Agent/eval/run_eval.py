#!/usr/bin/env python3
"""CI-runnable evaluation harness for production research metrics."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deep_research_from_scratch.entity_resolution.knowledge_base import get_knowledge_base
from deep_research_from_scratch.entity_resolution.resolver import resolve_entity_sync
from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.temporal.law_selector import extract_event_date, select_applicable_law
from deep_research_from_scratch.validation.alignment import score_alignment
from deep_research_from_scratch.validation.contamination import is_contaminated_source
from deep_research_from_scratch.validation.models import ResolvedEntity
from deep_research_from_scratch.validation.pipeline import run_post_write_validation


def _load_jsonl(path: Path) -> list[dict]:
    entries: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            entries.append(json.loads(line))
    return entries


def _synthetic_state(query: str) -> dict:
    sources = [
        RetrievedSource(
            url="https://indiankanoon.org/doc/sample/",
            title="Sample Case",
            source_index=1,
            authority_tier="primary",
            fetched=True,
            excerpt=f"Findings related to {query} with established legal principles.",
        )
    ]
    report = (
        f"## Executive Summary\nSummary for {query}.\n\n"
        "## Direct Answer\n[ESTABLISHED] The law supports the query topic.\n\n"
        "## Key Findings\nFinding supported by Sample Case.\n\n"
        "## Supporting Evidence\nEvidence from retrieved sources.\n\n"
        "## Source Analysis\nPrimary source quality is strong.\n\n"
        "## Counterpoints and Alternative Views\nNo major conflicts found.\n\n"
        "## Risks and Limitations\nStandard limitations apply.\n\n"
        "## Research Gaps\nNone identified.\n\n"
        "## Confidence Assessment\nOverall confidence is moderate.\n\n"
        "## References and Citations\n[1] Sample Case\n\n"
        "## Disclaimer\nThis is not legal advice."
    )
    return {
        "research_brief": query,
        "final_report": report,
        "notes": [f"Sample Case discusses {query}."],
        "raw_notes": [],
        "retrieved_sources": sources,
        "source_validations": [],
    }


def _eval_entity_resolution(entries: list[dict]) -> tuple[int, list[str]]:
    failures = 0
    lines: list[str] = []
    for entry in entries:
        query = entry["query"]
        expected = entry.get("expected_entity", "")
        min_conf = float(entry.get("min_entity_confidence", 70))
        resolved = resolve_entity_sync(query, skip_verification=True)
        if resolved is None or expected.lower() not in resolved.entity.lower():
            failures += 1
            lines.append(f"FAIL entity {query}: got {getattr(resolved, 'entity', None)}")
            continue
        if resolved.confidence < min_conf:
            failures += 1
            lines.append(f"FAIL confidence {query}: {resolved.confidence} < {min_conf}")
            continue
        lines.append(f"PASS entity {query}: {resolved.entity} ({resolved.confidence:.0f}%)")
    return failures, lines


def _eval_temporal(entries: list[dict]) -> tuple[int, list[str]]:
    failures = 0
    lines: list[str] = []
    for entry in entries:
        expected_law = entry.get("expected_law")
        if not expected_law:
            continue
        query = entry["query"]
        kb_entity, _ = get_knowledge_base().lookup(query)
        resolved = None
        if kb_entity:
            resolved = ResolvedEntity(
                entity=kb_entity.canonical_name,
                temporal_hint=kb_entity.temporal_hint,
                domain=kb_entity.domain,
            )
        event = extract_event_date(query, query, resolved)
        laws = select_applicable_law(event, "criminal")
        if expected_law not in laws.applicable_statutes:
            failures += 1
            lines.append(f"FAIL temporal {query}: expected {expected_law}, got {laws.applicable_statutes}")
        else:
            lines.append(f"PASS temporal {query}: {expected_law} applicable")
    return failures, lines


def _eval_contamination(entries: list[dict]) -> tuple[int, list[str]]:
    failures = 0
    lines: list[str] = []
    for entry in entries:
        must_not = entry.get("must_not_contaminate") or []
        if not must_not:
            continue
        query = entry["query"]
        resolved = resolve_entity_sync(query, skip_verification=True)
        if not resolved:
            continue
        for label in must_not:
            fake = RetrievedSource(
                url=f"https://example.com/{label.lower()}",
                title=f"{label} v Union of India",
                excerpt=f"Judgment about {label} unrelated matter.",
                fetched=True,
            )
            contaminated, reason = is_contaminated_source(fake, resolved, query)
            if not contaminated:
                failures += 1
                lines.append(f"FAIL contamination {query}/{label}: not detected")
            else:
                lines.append(f"PASS contamination {query}: blocked {label}")
    return failures, lines


def _write_report(report_lines: list[str], failures: int) -> Path:
    report_dir = ROOT / "eval" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = report_dir / f"eval_report_{stamp}.md"
    body = "\n".join(
        [
            "# Research Agent Eval Report",
            f"Generated: {datetime.now().isoformat()}",
            f"Failures: {failures}",
            "",
            *report_lines,
        ]
    )
    path.write_text(body, encoding="utf-8")
    return path


def main() -> int:
    report_lines: list[str] = []
    failures = 0

    golden_path = ROOT / "eval" / "golden_queries.jsonl"
    if golden_path.is_file():
        for entry in _load_jsonl(golden_path):
            query = entry["query"]
            state = _synthetic_state(query)
            _claims, metrics, verification = run_post_write_validation(state, {"passed": True})
            min_cov = float(entry.get("min_citation_coverage_pct", 0))
            if metrics.citation_coverage_pct < min_cov:
                failures += 1
                report_lines.append(
                    f"FAIL golden {query}: citation {metrics.citation_coverage_pct}% < {min_cov}%"
                )
            else:
                report_lines.append(
                    f"PASS golden {query}: confidence={metrics.overall_confidence_pct}%"
                )

    benchmark_dir = ROOT / "eval" / "benchmarks"
    benchmark_entries: list[dict] = []
    if benchmark_dir.is_dir():
        for path in sorted(benchmark_dir.glob("*.jsonl")):
            benchmark_entries.extend(_load_jsonl(path))

    if benchmark_entries:
        f, lines = _eval_entity_resolution(benchmark_entries)
        failures += f
        report_lines.extend(lines)
        f, lines = _eval_temporal(benchmark_entries)
        failures += f
        report_lines.extend(lines)
        f, lines = _eval_contamination(benchmark_entries)
        failures += f
        report_lines.extend(lines)

    report_path = _write_report(report_lines, failures)
    print(f"Report written to {report_path}")
    for line in report_lines:
        print(line)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
