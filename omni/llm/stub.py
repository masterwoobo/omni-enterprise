"""Deterministic stub provider — for tests + CI.

Behavior:
  - Returns SHA-derived "responses" so the same prompt → same output
  - Reports realistic-looking token counts (input ~ words(prompt), output ~ N)
  - Reports cost based on a stub rate card so budget tests have non-zero math
  - `set_failure(...)` lets tests inject `LLMUnavailable` / `LLMError` to
    exercise error paths
"""
from __future__ import annotations

import hashlib
from typing import Optional

from omni.llm.base import (
    LLMProvider, LLMResponse, LLMUsage, LLMError, LLMUnavailable,
)


# Stub rate card — same shape as real Anthropic/OpenAI pricing
_RATE_PER_M_INPUT_USD = 3.00     # $3 / 1M input tokens
_RATE_PER_M_OUTPUT_USD = 15.00   # $15 / 1M output tokens


def _approx_tokens(s: str) -> int:
    """Rough token count: 1 token ≈ 4 chars."""
    return max(1, len(s) // 4)


class StubProvider:
    name = "stub"
    default_model = "stub-deterministic-v1"

    def __init__(self):
        self._fail_with: Optional[Exception] = None
        self._call_count = 0

    # ----- test injection ------------------------------------------------ #
    def set_failure(self, exc: Optional[Exception]) -> None:
        """Make next .complete() raise. Pass None to clear."""
        self._fail_with = exc

    def reset(self) -> None:
        self._fail_with = None
        self._call_count = 0

    @property
    def calls_made(self) -> int:
        return self._call_count

    # ----- protocol ------------------------------------------------------ #
    def complete(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        system: Optional[str] = None,
    ) -> LLMResponse:
        self._call_count += 1
        if self._fail_with is not None:
            raise self._fail_with

        if not isinstance(prompt, str) or not prompt.strip():
            raise LLMError("empty prompt")

        used_model = model or self.default_model

        # Deterministic body: take first 32 hex chars of sha256(prompt) as
        # part of the response so different prompts → different replies.
        h = hashlib.sha256(prompt.encode()).hexdigest()
        text = (
            f"[stub:{used_model}] received {len(prompt)} chars, "
            f"system={system!r}, sha-prefix={h[:16]}"
        )
        # Cap response by max_tokens-equivalent
        if len(text) > max_tokens * 4:
            text = text[: max_tokens * 4]

        in_tok = _approx_tokens(prompt) + (_approx_tokens(system) if system else 0)
        out_tok = _approx_tokens(text)
        cost = (
            in_tok * (_RATE_PER_M_INPUT_USD / 1_000_000)
            + out_tok * (_RATE_PER_M_OUTPUT_USD / 1_000_000)
        )

        return LLMResponse(
            text=text,
            model=used_model,
            usage=LLMUsage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_cost_usd=cost,
            ),
            finish_reason="stop",
            raw={"stub": True, "call_count": self._call_count},
        )
