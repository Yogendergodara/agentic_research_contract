"""Tests for smalltalk detection and its integration with the context pipeline.

Regression tests for the bug where "ok" / "ok thankyou" after a legal answer was
rewritten into the previous legal question and re-triggered full research.
"""

from __future__ import annotations

import pytest

from legal_ai_platform.context.context_manager import ContextManager, ContextSummary
from legal_ai_platform.context.query_rewriter import QueryRewriter
from legal_ai_platform.intent_classification.smalltalk import is_smalltalk


_LEGAL_HISTORY = [
    {"role": "user", "content": "Can an employee sue for wrongful termination under the Industrial Disputes Act and also file a criminal harassment complaint against the HR head?"},
    {"role": "assistant", "content": "Yes, an employee in India can simultaneously pursue a wrongful termination claim under the Industrial Disputes Act, 1947 (a civil remedy) and a criminal harassment complaint under BNS/IPC 509 against the HR head. These are distinct legal domains and Indian law permits parallel proceedings unless barred." * 2},
]


class TestIsSmalltalk:
    @pytest.mark.parametrize(
        "message",
        [
            "ok",
            "OK",
            "okay",
            "ok thankyou",
            "ok thank you",
            "thanks",
            "thanks a lot",
            "Thank you so much!!",
            "great, thanks!",
            "got it",
            "okkk",
            "hiii",
            "hello",
            "good morning",
            "bye",
            "understood",
            "ok bye",
            "thanks bro",
            "acha ok",
        ],
    )
    def test_positive(self, message: str) -> None:
        assert is_smalltalk(message) is True

    @pytest.mark.parametrize(
        "message",
        [
            "ok what about maternity leave",
            "thanks, but what is section 509",
            "yes",           # may be a real answer to a clarification question
            "no",
            "yes please proceed",
            "help me with my case",
            "Hi, what is the punishment for theft under BNS 303?",
            "ok so can she appeal the order",
            "what does that judgment mean",
            "",
        ],
    )
    def test_negative(self, message: str) -> None:
        assert is_smalltalk(message) is False


class TestContextManagerSmalltalk:
    def test_ack_is_not_follow_up(self) -> None:
        """'ok' after a legal answer must NOT be treated as a follow-up."""
        summary = ContextManager().process("ok", _LEGAL_HISTORY)
        assert summary.is_follow_up is False

    def test_ack_combination_is_not_follow_up(self) -> None:
        summary = ContextManager().process("ok thankyou", _LEGAL_HISTORY)
        assert summary.is_follow_up is False

    def test_real_follow_up_still_detected(self) -> None:
        summary = ContextManager().process("what about her pension", _LEGAL_HISTORY)
        assert summary.is_follow_up is True


class TestQueryRewriterSmalltalk:
    @pytest.mark.asyncio
    async def test_smalltalk_never_rewritten(self) -> None:
        """Even if marked follow-up, an acknowledgment must pass through unchanged."""
        summary = ContextSummary(
            recent_messages=_LEGAL_HISTORY,
            current_topic="wrongful termination",
            is_follow_up=True,
        )

        class ExplodingLlm:
            async def call(self, *args, **kwargs):
                raise AssertionError("LLM must not be called for smalltalk")

        rewriter = QueryRewriter(ExplodingLlm())
        assert await rewriter.rewrite("ok thankyou", summary) == "ok thankyou"
        assert await rewriter.rewrite("thanks a lot", summary) == "thanks a lot"

    @pytest.mark.asyncio
    async def test_real_follow_up_still_goes_to_llm(self) -> None:
        summary = ContextSummary(
            recent_messages=_LEGAL_HISTORY,
            current_topic="wrongful termination",
            is_follow_up=True,
        )

        class RecordingLlm:
            called = False

            async def call(self, *args, **kwargs):
                RecordingLlm.called = True
                return "Can the employee also claim pension after wrongful termination?"

        rewriter = QueryRewriter(RecordingLlm())
        result = await rewriter.rewrite("what about her pension", summary)
        assert RecordingLlm.called is True
        assert "pension" in result.lower()
