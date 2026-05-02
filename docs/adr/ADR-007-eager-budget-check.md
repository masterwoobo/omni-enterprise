# ADR-007 — LLM budget check happens BEFORE provider call, not after

**Status:** Accepted · 2026-04-30

## Context

Each LLM call is metered against the Org's monthly budget cap. The natural place to record cost is *after* the provider returns (we don't know the actual usage until then). The natural place to *check* the cap could be either before (eager) or after (lazy).

## Decision

**Eager: check the budget BEFORE invoking the provider.** If the running total ≥ cap, raise `BudgetExceeded` immediately and never call the provider.

After the call returns, we charge the actual usage to the running total. This means a single call can push the cap over its limit; we accept that — it's bounded by one call's cost.

## Why eager wins

1. **A blown budget should not increase the spend.** If a runaway loop fires 10,000 calls and the cap is at $100, we want call #2 onward to be free (DoS prevention). Lazy checking would charge for thousands of calls before the limit fires.
2. **Predictable cost cap.** "We will spend at most $cap + max-single-call-cost per month per org" is a contract we can sell. With lazy checking the upper bound is "cap + concurrent-burst" which depends on workload.
3. **Customer dashboard.** Customers see "blocked: budget exceeded" rather than "successful but over budget."
4. **Provider failure semantics.** If the provider call fails, we don't want to have already deducted from budget. Eager check + post-call charge preserves "you only pay for successful calls" — see test `[CALL] provider failure does NOT charge budget`.

## What we accept

The "burst overshoot" of one call's worth. With caps in the $50–$120 range (per-seat) and call costs in the $0.001–$0.10 range, this is < 1% overshoot.

## Pseudocode

```python
def call(ctx, prompt, ...):
    budget.check(ctx.org_id)        # raises BudgetExceeded if used >= cap
    resp = provider.complete(...)   # may raise LLMUnavailable
    cost.record(...)                # log first
    budget.charge(ctx.org_id, ...)  # then charge
    return resp
```

If `provider.complete` raises, we never charge. If `cost.record` fails, we still charge (cost log is best-effort, budget is the contract).

## Why not lazy

We considered "let the call go through, then refuse the next one" — looks the same in steady state, but the failure mode (an attacker repeatedly probing while throttled) is much worse: they get LLM responses they shouldn't.

## Consequences

- `omni/llm/__init__.py:call` orders ops as: budget.check → provider → cost.record → budget.charge
- Tests `[CALL] budget exceeded → no provider call` and `[CALL] provider failure does NOT charge` lock this in
- Customer billing reconciliation: cost log is source of truth for invoicing; budget tracker is for live gating only
- Phase 2 RedisBudget keeps the same ordering with INCRBY-after-call semantics
