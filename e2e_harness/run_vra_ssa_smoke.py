#!/usr/bin/env python3
"""VRA smoke — Software Support Agreement (delegates to vendor suite SSA case)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from bootstrap_env import apply_golden_review_defaults, load_env, setup_pythonpath

load_env()
os.environ.setdefault("GOLDEN_LLM_PROFILE_FORCE", "true")
os.environ.setdefault("REVIEW_PIPELINE_MODE", "serial_hybrid")
apply_golden_review_defaults()
setup_pythonpath()

from run_vra_vendor_suite import FIXTURES, _load_case, _run_case  # noqa: E402
from review_agent.clients.document_client import DocumentMCPClient  # noqa: E402


async def main() -> int:
    case = _load_case(FIXTURES / "ssa_e2e.json")
    client = DocumentMCPClient(os.environ.get("DOCUMENT_SERVER_URL", "http://localhost:8003"))
    code, _ = await _run_case(client, case)
    return code


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))