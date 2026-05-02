"""Anthropic provider.

Phase 1 placeholder. Real implementation lives in Phase 2 M4 once the
`anthropic` Python SDK is part of `pyproject.toml`. This module verifies the
config exists at startup so customers get an early error instead of a
mid-request failure.
"""
from __future__ import annotations

import os
from typing import Optional

from omni.llm.base import (
    LLMProvider, LLMResponse, LLMUsage, LLMError, LLMUnavailable,
)


# Pricing (per 1M tokens). Source: Anthropic pricing page; check on
# Phase 2 implementation.
_PRICING = {
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5":  (0.25, 1.25),
    "claude-opus-4-6":   (15.00, 75.00),
}
_DEFAULT_MODEL = "claude-sonnet-4-6"


class AnthropicProvider:
    name = "anthropic"
    default_model = _DEFAULT_MODEL

    def __init__(self, api_key: Optional[str] = None):
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not self._api_key:
            # Don't raise here — we want get_provider("anthropic") to succeed
            # so config can be inspected. Calls fail with a clear message.
            self._api_key = None
        # IMPORTANT — Phase 2 must enforce training opt-out at request level
        # via extra_headers / metadata as required by the SDK version.
        self._opt_out_training = True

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
        if self._api_key is None:
            raise LLMError(
                "ANTHROPIC_API_KEY not configured; "
                "set the env var or use OMNI_LLM_PROVIDER=stub for tests"
            )
        # Phase 2: real call goes here. Phase 1 raises so accidental
        # invocations during tests are loud.
        raise LLMError(
            "AnthropicProvider.complete is a Phase 1 placeholder — "
            "real implementation is OMNI-LLM-001 (Phase 2 M4). "
            "Until then use OMNI_LLM_PROVIDER=stub."
        )
