# ADR-004 — Anthropic as default LLM provider

**Status:** Accepted · 2026-04-30

## Context

Trust Center promise #1: "Your data is not used to train our models." We need an LLM provider that backs this contractually and a fallback story when customers reject the default.

## Decision

**Anthropic Claude** as the default provider for both completion and embedding contexts. Provider selection is per-Org configurable (see `omni.llm.get_provider`); switching providers is an Org-Admin action with no code change required.

Defaults:
- Completion: `claude-sonnet-4-6`
- Rerank: `claude-haiku-4-5` (cheaper, sufficient for ranking)
- Vision (Phase 2 PPT/image OCR): `claude-sonnet-4-6`

## Why Anthropic

1. **Training opt-out is a contract term**, not a setting that can be reset. Our DPA references this directly.
2. **Atlas already uses Anthropic** — code paths for cost tracking and budget gates port over verbatim.
3. **Long context window** simplifies our chunking strategy: we can feed top-50 reranked chunks into a single answer call without aggressive token budgeting.
4. **Tool use API** enables Phase 3 agentic flows (DSAR fulfillment, smart proposals).

## What customers can swap to

| Provider | Phase | Notes |
|---|---|---|
| Azure OpenAI | M4 | EU/US regions; SOC 2 Type II; some customers prefer Microsoft contractual relationship |
| AWS Bedrock | M4 | Multi-model proxy; data stays in customer's AWS account |
| OpenAI direct | M4 | Default opt-out for training requires Enterprise tier |
| Self-hosted vLLM | Phase 3 | For regulated customers; we provide chart, customer hosts |

## What we won't default to

Free-tier OpenAI / Gemini / public DeepSeek / etc. Their default training position is opt-IN, which is incompatible with Trust Center promise #1 absent commercial agreement.

## Consequences

- `omni/llm/anthropic.py` is the production provider
- Pricing pinned per model in `_PRICING` dict; refresh quarterly
- Cost dashboard shows a `provider` column so customers can A/B test
- Internal eval harness (Phase 3) measures answer quality across providers so we can publish honest comparisons rather than "trust us"
- Anthropic API key rotation: every 90 days minimum; KMS-stored
