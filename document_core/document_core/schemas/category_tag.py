"""Structured LLM batch output for policy section category tagging."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class SectionCategoryTag(BaseModel):
    section_id: str = Field(..., min_length=1)
    categories: list[str] = Field(
        default_factory=list,
        description="1-5 taxonomy labels from allowed set",
    )

    @field_validator("section_id", mode="before")
    @classmethod
    def _coerce_section_id(cls, value: object) -> object:
        # Mistral often returns numeric section_ids (1, 2, 3); schema expects str.
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(int(value) if float(value).is_integer() else value)
        return value


class BatchSectionCategoryTagResult(BaseModel):
    """Section category batch + optional document-level product_family (piggyback)."""

    product_family: str | None = Field(
        default=None,
        description=(
            "Document-level product family for the whole policy: "
            "core|platform|ai|advisory|government|third_party|unknown"
        ),
    )
    items: list[SectionCategoryTag] = Field(
        default_factory=list,
        description="One entry per section in the batch",
    )
