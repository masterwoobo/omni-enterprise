"""LLM provider abstraction.

Single entry point: `call(ctx, prompt, ...)` — does (in order):

    1. budget check (Org's monthly cap)            → BudgetExceeded
    2. provider lookup based on Org config         → defaults to Anthropic
    3. invoke provider with prompt
    4. record cost in cost log
    5. return response

Callers MUST pass a TenantContext so cost is attributed correctly. The
budget check + cost log are inside the provider call, not optional. There's
no "fast path" that skips them.

Phase 1 ships: stub, anthropic (placeholder).
Phase 2 adds: openai, azure, bedrock, local-vllm.
"""
from __future__ import annotations

import os
from typing import Optional

from omni.llm.base import (
    LLMProvider,
    LLMResponse,
    LLMUsage,
    LLMError,
    LLMUnavailable,
    BudgetExceeded,
)
from omni.llm.budget import BudgetTracker, InMemoryBudget
from omni.llm.cost import CostLog, InMemoryCostLog
from omni.llm.stub import StubProvider


__all__ = [
    "LLMProvider",
    "LLMResponse",
    "LLMUsage",
    "LLMError",
    "LLMUnavailable",
    "BudgetExceeded",
    "BudgetTracker",
    "InMemoryBudget",
    "CostLog",
    "InMemoryCostLog",
    "StubProvider",
    "get_provider",
    "call",
]


_provider_cache: dict[str, LLMProvider] = {}
_budget: Optional[BudgetTracker] = None
_cost: Optional[CostLog] = None


def _default_budget() -> BudgetTracker:
    global _budget
    if _budget is None:
        _budget = InMemoryBudget()
    return _budget


def _default_cost() -> CostLog:
    global _cost
    if _cost is None:
        _cost = InMemoryCostLog()
    return _cost


def get_provider(name: Optional[str] = None) -> LLMProvider:
    """Resolve a provider by name (or env default).

    Phase 1: only `stub` and `anthropic` are wired. Anthropic in Phase 1 is a
    soft-stub that requires an env API key and is otherwise inert.
    """
    name = (name or os.environ.get("OMNI_LLM_PROVIDER", "stub")).lower()
    if name in _provider_cache:
        return _provider_cache[name]

    if name == "stub":
        prov: LLMProvider = StubProvider()
    elif name == "anthropic":
        from omni.llm.anthropic import AnthropicProvider
        prov = AnthropicProvider()
    elif name == "openai":
        # Phase 2
        raise LLMError("openai provider lands in Phase 2 M4")
    elif name == "bedrock":
        raise LLMError("bedrock provider lands in Phase 2 M4")
    elif name == "azure":
        raise LLMError("azure provider lands in Phase 2 M4")
    else:
        raise LLMError(f"unknown LLM provider: {name!r}")

    _provider_cache[name] = prov
    return prov


def call(
    ctx,
    prompt: str,
    *,
    model: Optional[str] = None,
    max_tokens: int = 1024,
    temperature: float = 0.0,
    system: Optional[str] = None,
    purpose: str = "general",
    provider: Optional[str] = None,
    budget: Optional[BudgetTracker] = None,
    cost_log: Optional[CostLog] = None,
) -> LLMResponse:
    """High-level call. Apply budget gate → invoke → log cost.

    Returns LLMResponse. Raises:
      - BudgetExceeded  before any provider call
      - LLMUnavailable  if provider transient fails
      - LLMError        for any other provider error
    """
    budget = budget or _default_budget()
    cost_log = cost_log or _default_cost()
    prov = get_provider(provider)

    # Budget gate FIRST — never call provider if Org is over cap
    budget.check(ctx.org_id)

    resp = prov.complete(
        prompt=prompt,
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
    )

    # Record cost — every successful call writes a row
    cost_log.record(
        org_id=ctx.org_id,
        workspace_id=getattr(ctx, "active_workspace_id", None),
        user_id=ctx.user_id,
        provider=prov.name,
        model=resp.model,
        purpose=purpose,
        usage=resp.usage,
    )
    budget.charge(ctx.org_id, resp.usage.total_cost_usd)

    return resp


def reset_for_tests() -> None:
    """Clear caches between tests."""
    global _budget, _cost
    _provider_cache.clear()
    _budget = None
    _cost = None
