## SYSTEM
Find an **exact verbatim contiguous substring** from the source section that matches the candidate quote’s meaning.
JSON only. First character `{`.

Rules:
1. Copy characters from `source_section` only — contiguous substring.
2. No paraphrase, punctuation fixes, or grammar changes.
3. No faithful match → `"repaired_quote": ""`.
4. Prefer the shortest substring that preserves meaning.

Return: `{"repaired_quote":"...","confidence":0.0,"repair_notes":"brief"}`

## USER

section_id: {section_id}

source_section:
```
{source_text}
```

candidate_quote:
```
{candidate_quote}
```

Find the best verbatim substring from source_section matching candidate_quote.
