"""Compare prompt version selection (IPC0-R + decisive-bias opt-in)."""

from __future__ import annotations

from pathlib import Path

from review_agent.config import ReviewSettings, get_settings

_PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


def _decisive_path(base_name: str) -> Path:
    """Map foo.md → foo_decisive.md; foo_v1.md → foo_v1_decisive.md."""
    stem = Path(base_name).stem
    return _PROMPTS / f"{stem}_decisive.md"


def obligation_compare_prompt_path(settings: ReviewSettings | None = None) -> Path:
    """Return v1/v2 prompt file; decisive sibling when compare_decisive_bias_enabled."""
    cfg = settings or get_settings()
    if cfg.obligation_compare_prompt_v2_enabled:
        base = _PROMPTS / "obligation_compare_v2.md"
        label_base = "obligation_compare_v2.md"
    else:
        base = _PROMPTS / "obligation_compare_v1.md"
        label_base = "obligation_compare_v1.md"
    if not base.is_file():
        base = _PROMPTS / "obligation_compare.md"
        label_base = "obligation_compare.md"
    if cfg.compare_decisive_bias_enabled:
        decisive = _decisive_path(label_base)
        if decisive.is_file():
            return decisive
    return base


def section_compare_prompt_path(settings: ReviewSettings | None = None) -> Path:
    """Return section_compare.md or section_compare_decisive.md when opt-in flag is on."""
    cfg = settings or get_settings()
    base = _PROMPTS / "section_compare.md"
    if cfg.compare_decisive_bias_enabled:
        decisive = _PROMPTS / "section_compare_decisive.md"
        if decisive.is_file():
            return decisive
    return base


def active_obligation_compare_prompt_label(settings: ReviewSettings | None = None) -> str:
    cfg = settings or get_settings()
    path = obligation_compare_prompt_path(cfg)
    name = path.name
    if name.endswith("_decisive.md"):
        core = name.replace("_decisive.md", "").replace("obligation_compare_", "")
        return f"{core}+decisive" if core in {"v1", "v2"} else "decisive"
    if "v2" in name:
        return "v2"
    if "v1" in name:
        return "v1"
    return "legacy"


def active_section_compare_prompt_label(settings: ReviewSettings | None = None) -> str:
    cfg = settings or get_settings()
    path = section_compare_prompt_path(cfg)
    return "decisive" if path.name.endswith("_decisive.md") else "default"


def active_compare_prompt_labels(settings: ReviewSettings | None = None) -> dict[str, str]:
    cfg = settings or get_settings()
    return {
        "section": active_section_compare_prompt_label(cfg),
        "obligation": active_obligation_compare_prompt_label(cfg),
        "compare_decisive_bias_enabled": (
            "true" if cfg.compare_decisive_bias_enabled else "false"
        ),
    }
