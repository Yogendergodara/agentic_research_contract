"""Qwen-safe Contract Q&A parsing (thinking / fences / reasoning_content)."""

from __future__ import annotations

import pytest

from legal_ai_platform.agents.contracts.qa_llm import (
    HttpContractQaLLM,
    _extract_json_object,
    _message_text,
    parse_contract_qa_json,
)


def test_message_text_falls_back_to_reasoning_content():
    assert _message_text({"content": None, "reasoning_content": '{"found": true}'}) == (
        '{"found": true}'
    )


def test_extract_json_from_markdown_fence():
    raw = 'Here is the answer:\n```json\n{"question_type":"explain","found":true,"summary":"Penalty applies.","confidence":0.9}\n```'
    data = _extract_json_object(raw)
    assert data is not None
    assert data["summary"] == "Penalty applies."


def test_parse_contract_qa_json_accepts_fenced_payload():
    result = parse_contract_qa_json(
        '```json\n{"question_type":"explain","found":true,'
        '"summary":"€2000 contractual penalty per breach.",'
        '"contract_quote":"contractual penalty","confidence":0.95}\n```'
    )
    assert result.raw_ok is True
    assert "2000" in result.summary or "penalty" in result.summary.lower()


@pytest.mark.asyncio
async def test_contract_qa_disables_thinking_and_reads_reasoning(monkeypatch):
    llm = HttpContractQaLLM(
        api_key="k",
        base_url="https://example.test/v1",
        model="qwen3.6-27b",
    )
    captured: dict = {}

    async def _fake_retry(**kwargs):
        captured["payload"] = kwargs["payload"]
        return {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "reasoning_content": (
                            '{"question_type":"explain","found":true,'
                            '"summary":"Breach triggers a 2000 euro penalty.",'
                            '"contract_quote":"2000","confidence":0.9}'
                        ),
                    }
                }
            ]
        }, 0

    monkeypatch.setenv("LLM_ENABLE_THINKING", "false")
    monkeypatch.setattr(
        "legal_ai_platform.agents.contracts.qa_llm.post_chat_completions_with_retry",
        _fake_retry,
    )
    result = await llm.answer(
        query="What happens on breach?",
        contract_text="Penalty 2000 euros.",
        history_text="",
        memory_text="",
    )
    assert captured["payload"].get("chat_template_kwargs") == {"enable_thinking": False}
    assert result.raw_ok is True
    assert "penalty" in result.summary.lower()
