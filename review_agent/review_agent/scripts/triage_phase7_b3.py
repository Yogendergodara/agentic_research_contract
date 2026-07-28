"""B3-R0 triage CLI: classify Phase7 ungrounded B3 rows (WAVE_5_B3_PLAN)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from review_agent.clients.document_client import DocumentMCPClient  # noqa: E402
from review_agent.services.b3_triage import (  # noqa: E402
    enrich_triage_with_live_mcp,
    triage_dump,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dump",
        type=Path,
        required=True,
        help="ungrounded_dump.json from dump_phase7_ungrounded.py",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write triage JSON (default: <dump_dir>/b3_triage.json)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Read-only MCP spot-check (get_section + verify_*) against archive findings",
    )
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=None,
        help="Smoke archive dir (default: dump['archive'])",
    )
    parser.add_argument(
        "--document-server-url",
        default=None,
        help="MCP base URL (default: DOCUMENT_SERVER_URL or http://localhost:8003)",
    )
    parser.add_argument(
        "--live-sides",
        choices=("failed", "both"),
        default="failed",
        help="Which sides to spot-check (default: failed only — lowest cost)",
    )
    args = parser.parse_args()
    if not args.dump.is_file():
        raise SystemExit(f"dump not found: {args.dump}")
    dump = json.loads(args.dump.read_text(encoding="utf-8"))
    report = triage_dump(dump)

    if args.live:
        archive = args.archive_dir
        if archive is None:
            raw = dump.get("archive")
            archive = Path(raw) if raw else None
        if archive is None or not archive.is_dir():
            raise SystemExit(
                "--live requires a valid --archive-dir or dump['archive'] directory"
            )
        base_url = (
            args.document_server_url
            or os.environ.get("DOCUMENT_SERVER_URL")
            or "http://localhost:8003"
        )

        async def _run_live() -> dict:
            async with DocumentMCPClient.open(base_url) as client:
                return await enrich_triage_with_live_mcp(
                    report,
                    archive_dir=archive,
                    client=client,
                    sides=args.live_sides,
                )

        report = asyncio.run(_run_live())

    out = args.output or (args.dump.parent / "b3_triage.json")
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"b3_count={report['b3_count']}")
    print(f"by_b3_sub={report['by_b3_sub']}")
    print(f"b3a_plus_b3c={report['b3a_plus_b3c']}")
    print(f"provisional_code_gate_pass={report['provisional_code_gate_pass']}")
    if report.get("live_mcp"):
        lm = report["live_mcp"]
        print(f"live_mcp={lm.get('by_b3_sub_live')}")
        print(
            "live_stats="
            f"errors={lm.get('live_errors')} "
            f"empty={lm.get('live_empty_section')} "
            f"pass={lm.get('live_mcp_pass')} "
            f"refined={lm.get('refined_from_offline')}"
        )
    print(f"wrote={out}")


if __name__ == "__main__":
    main()
