"""LLM Provider Protocol + value types + errors.

Every concrete provider (Anthropic, OpenAI, Bedrock, Azure, vLLM) implements
`LLMProvider`. Callers in API + ingest hold a `LLMProvider`, never a concrete
type.

Cost is reported in `LLMUsage` denominated in USD micro-cents (1e-6 USD) to
avoid float rounding issues when accumulating millions of calls.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol


# ──────────────────────────────────────────────────────────────────────── #
# Errors
# ──────────────────────────────────────────────────────────────────────── #

class LLMError(Exception):
    """Base for any LLM-layer failure."""


class LLMUnavailable(LLMError):
    """Provider transient: timeout, 5xx, rate limit. Caller may retry."""


class BudgetExceeded(LLMError):
    """Org has exhausted its monthly budget. Caller must NOT retry."""

    def __init__(self, org_id: str, used_usd: float, cap_usd: float):
        self.org_id = str(org_id)
        self.used_usd = used_usd
        self.cap_usd = cap_usd
        super().__init__(
            f"budget exceeded for org {org_id}: ${used_usd:.4f} of ${cap_usd:.4f} cap"
        )


# ──────────────────────────────────────────────────────────────────────── #
# Value types
# ──────────────────────────────────────────────────────────────────────── #

@dataclass(frozen=True)
class LLMUsage:
    """Token + cost accounting for one call.

    Cost computed by the provider using its rate card; provider is the
    source of truth so we don't drift if pricing changes.
    """
    input_tokens: int
    output_tokens: int
    total_cost_usd: float = 0.0   # USD; 0 for stub/local providers

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    usage: LLMUsage
    finish_reason: str = "stop"   # stop | length | content_filter | tool_use
    raw: Optional[dict] = field(default=None)


# ──────────────────────────────────────────────────────────────────────── #
# Provider Protocol
# ──────────────────────────────────────────────────────────────────────── #

class LLMProvider(Protocol):
    """Contract every provider must satisfy.

    Implementations MUST:
      - Be deterministic-given-temperature=0 enough for reranking to be stable
      - Report accurate `LLMUsage` (or 0 for free providers)
      - Set `name` so cost log can attribute correctly
      - Raise `LLMUnavailable` for retryable errors only
      - Raise `LLMError` for permanent failures
    """

    name: str
    default_model: str

    def complete(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        system: Optional[str] = None,
    ) -> LLMResponse:
        """Single-shot text completion. Sync (FastAPI threadpool runs it)."""
        ...
