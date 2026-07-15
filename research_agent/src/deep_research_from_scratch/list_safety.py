"""Numbered-list safety nets — strip blanks, renumber, detect structural problems."""

from __future__ import annotations

import re

_BLANK_ITEM_RE = re.compile(
    r"^\s*\d+\.\s*\[Analysis of this point continues",
    re.IGNORECASE | re.MULTILINE,
)
_NUMBERED_ITEM_RE = re.compile(r"^\s*(\d+)\.\s*(.*)$", re.MULTILINE)
_PLACEHOLDER_PATTERNS = (
    "analysis of this point continues",
    "step details not generated",
    "please ask again",
    "details not available",
    "not generated",
    "content not generated",
)


def _is_blank_list_content(content: str) -> bool:
    stripped = (content or "").strip()
    if not stripped:
        return True
    lower = stripped.lower()
    return any(p in lower for p in _PLACEHOLDER_PATTERNS)


def numbered_list_has_problems(text: str) -> bool:
    """True when numbered lists have blanks, placeholders, or duplicate numbers."""
    items = _NUMBERED_ITEM_RE.findall(text or "")
    if len(items) < 3:
        return False
    numbers = [int(n) for n, _ in items]
    if len(numbers) != len(set(numbers)):
        return True
    return any(_is_blank_list_content(content) for _, content in items)


def renumber_sequential_lists(text: str) -> str:
    """Renumber each contiguous numbered-list block starting from 1."""
    lines = (text or "").split("\n")
    result: list[str] = []
    counter = 0
    prev_was_list_item = False

    for line in lines:
        match = re.match(r"^(\s*)(\d+)\.\s*(.+)$", line)
        if match:
            indent, _, content = match.groups()
            counter += 1
            result.append(f"{indent}{counter}. {content}")
            prev_was_list_item = True
        else:
            if prev_was_list_item and not line.strip():
                counter = 0
            prev_was_list_item = False
            result.append(line)
    return "\n".join(result)


def strip_blank_list_items(text: str) -> str:
    """Remove placeholder/blank numbered items and renumber what remains."""
    if not text:
        return text
    lines = text.split("\n")
    kept: list[str] = []
    for line in lines:
        if _BLANK_ITEM_RE.match(line):
            continue
        m = re.match(r"^(\s*)(\d+)\.\s*(.*)$", line)
        if m and _is_blank_list_content(m.group(3)):
            continue
        kept.append(line)
    return renumber_sequential_lists("\n".join(kept))
