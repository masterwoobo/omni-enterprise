"""LLM layer tests — provider routing, budget gate, cost log, error paths.

Stdlib + sys.modules stubs (for SQLAlchemy/Pydantic that omni.tenancy.context
needs). Tests target the real omni.llm.* modules.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

# Boot SA stubs
HERE = os.path.dirname(os.path.abspath(__file__))
boot = open(os.path.join(HERE, "run_real_engine.py")).read()
boot = boot.split("# ============================================================ #\n# Now we can import the REAL omni source.")[0]
exec(boot)

PROJ = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, PROJ)

from omni.llm import (                                             # noqa: E402
    StubProvider, InMemoryBudget, InMemoryCostLog,
    LLMError, LLMUnavailable, BudgetExceeded,
    call, get_provider, reset_for_tests,
)
from omni.llm.base import LLMResponse, LLMUsage                     # noqa: E402
from omni.llm.budget import _current_month_key                      # noqa: E402
from omni.tenancy.context import TenantContext                       # noqa: E402
from omni.models.tenant import OrgRole                               # noqa: E402


# Helper context
def make_ctx(org_id=None, user_id=None):
    return TenantContext(
        user_id=user_id or uuid.uuid4(),
        user_email="test@test",
        org_id=org_id or uuid.uuid4(),
        org_role=OrgRole.MEMBER,
    )


CASES = []
def case(d):
    def deco(fn): CASES.append((d, fn)); return fn
    return deco


# ===== StubProvider behaviour ===== #

@case("[STUB] determinism: same prompt → same response")
def t1():
    p = StubProvider()
    r1 = p.complete("hello world")
    r2 = p.complete("hello world")
    assert r1.text == r2.text
    assert r1.model == r2.model

@case("[STUB] different prompts → different responses")
def t2():
    p = StubProvider()
    r1 = p.complete("alpha")
    r2 = p.complete("beta")
    assert r1.text != r2.text

@case("[STUB] empty prompt raises LLMError")
def t3():
    p = StubProvider()
    try:
        p.complete("")
        assert False
    except LLMError:
        pass

@case("[STUB] cost > 0 with non-trivial prompt")
def t4():
    p = StubProvider()
    r = p.complete("a" * 4000)  # ~1000 tokens
    assert r.usage.total_cost_usd > 0
    assert r.usage.input_tokens >= 100

@case("[STUB] set_failure injects error")
def t5():
    p = StubProvider()
    p.set_failure(LLMUnavailable("simulated"))
    try:
        p.complete("x")
        assert False
    except LLMUnavailable:
        pass
    p.set_failure(None)
    p.complete("x")  # works again

@case("[STUB] respects max_tokens cap")
def t6():
    p = StubProvider()
    r = p.complete("hello", max_tokens=2)
    # Response truncated to ~max_tokens * 4 chars
    assert len(r.text) <= 8 + 32  # cap + small margin

# ===== Budget tracker ===== #

@case("[BUDGET] no cap → check is no-op")
def t7():
    b = InMemoryBudget()
    org = uuid.uuid4()
    b.check(org)  # no raise
    b.charge(org, 1000.0)
    b.check(org)  # still no raise

@case("[BUDGET] cap of $0 = blocked from start")
def t8():
    org = uuid.uuid4()
    b = InMemoryBudget(caps={str(org): 0.0})
    try:
        b.check(org)
        assert False
    except BudgetExceeded:
        pass

@case("[BUDGET] cap reached after charges")
def t9():
    org = uuid.uuid4()
    b = InMemoryBudget(caps={str(org): 1.00})
    b.check(org)  # used=0 < cap=1
    b.charge(org, 0.50)
    b.check(org)  # used=0.5 < cap=1
    b.charge(org, 0.55)
    try:
        b.check(org); assert False
    except BudgetExceeded as e:
        assert e.cap_usd == 1.0

@case("[BUDGET] integer micro-cents avoid float drift")
def t10():
    org = uuid.uuid4()
    b = InMemoryBudget(caps={str(org): 0.30})
    # Charge $0.10 three times — naive float would land at 0.30000000000000004
    for _ in range(3):
        b.charge(org, 0.10)
    used = b.used(org)
    assert used == 0.30, f"got {used!r}"

@case("[BUDGET] month rollover resets used")
def t11():
    org = uuid.uuid4()
    b = InMemoryBudget(caps={str(org): 1.00})
    b.set_now(datetime(2026, 4, 15, tzinfo=timezone.utc).timestamp())
    b.charge(org, 0.95)
    assert b.used(org) == 0.95
    # Roll to next month
    b.set_now(datetime(2026, 5, 1, tzinfo=timezone.utc).timestamp())
    assert b.used(org) == 0.0
    b.check(org)  # fresh budget

@case("[BUDGET] charge across orgs isolated")
def t12():
    a, c = uuid.uuid4(), uuid.uuid4()
    b = InMemoryBudget(caps={str(a): 1.0, str(c): 1.0})
    b.charge(a, 0.5)
    assert b.used(a) == 0.5 and b.used(c) == 0.0


# ===== Cost log ===== #

@case("[COST] record + total_for")
def t13():
    log = InMemoryCostLog()
    org = uuid.uuid4()
    user = uuid.uuid4()
    log.record(
        org_id=org, workspace_id=None, user_id=user,
        provider="stub", model="m", purpose="test",
        usage=LLMUsage(input_tokens=10, output_tokens=20, total_cost_usd=0.001),
    )
    log.record(
        org_id=org, workspace_id=None, user_id=user,
        provider="stub", model="m", purpose="test",
        usage=LLMUsage(input_tokens=10, output_tokens=20, total_cost_usd=0.002),
    )
    assert log.total_for(org) == 0.003

@case("[COST] org isolation")
def t14():
    log = InMemoryCostLog()
    a, b = uuid.uuid4(), uuid.uuid4()
    log.record(org_id=a, workspace_id=None, user_id=uuid.uuid4(),
               provider="x", model="y", purpose="z",
               usage=LLMUsage(1, 1, 0.01))
    log.record(org_id=b, workspace_id=None, user_id=uuid.uuid4(),
               provider="x", model="y", purpose="z",
               usage=LLMUsage(1, 1, 99.0))
    assert log.total_for(a) == 0.01

@case("[COST] entries filterable by purpose")
def t15():
    log = InMemoryCostLog()
    org = uuid.uuid4()
    user = uuid.uuid4()
    for purpose in ["search", "search", "rerank", "summary"]:
        log.record(org_id=org, workspace_id=None, user_id=user,
                   provider="s", model="m", purpose=purpose,
                   usage=LLMUsage(1, 1, 0.001))
    rows = log.entries(org_id=org, purpose="search")
    assert len(rows) == 2


# ===== Provider routing ===== #

@case("[ROUTE] default = stub when env not set")
def t16():
    reset_for_tests()
    os.environ.pop("OMNI_LLM_PROVIDER", None)
    p = get_provider()
    assert p.name == "stub"

@case("[ROUTE] explicit override")
def t17():
    reset_for_tests()
    p = get_provider("stub")
    assert p.name == "stub"

@case("[ROUTE] unknown provider raises")
def t18():
    reset_for_tests()
    try:
        get_provider("totally-fake")
        assert False
    except LLMError:
        pass

@case("[ROUTE] anthropic provider exists but blocks (Phase 1 placeholder)")
def t19():
    reset_for_tests()
    p = get_provider("anthropic")
    assert p.name == "anthropic"
    try:
        p.complete("test")
        assert False, "Phase 1 anthropic must not actually call"
    except LLMError as e:
        assert "Phase 1" in str(e) or "ANTHROPIC_API_KEY" in str(e)


# ===== call() integration ===== #

@case("[CALL] happy path: stub → cost recorded → budget charged")
def t20():
    reset_for_tests()
    org = uuid.uuid4()
    ctx = make_ctx(org_id=org)
    budget = InMemoryBudget(caps={str(org): 10.00})
    cost = InMemoryCostLog()

    resp = call(ctx, "hello world", provider="stub", budget=budget, cost_log=cost)
    assert resp.text.startswith("[stub:")
    entries = cost.entries(org_id=org)
    assert len(entries) == 1
    assert entries[0].provider == "stub"
    assert entries[0].purpose == "general"
    assert budget.used(org) > 0

@case("[CALL] budget exceeded → no provider call, no cost log entry")
def t21():
    reset_for_tests()
    org = uuid.uuid4()
    ctx = make_ctx(org_id=org)
    budget = InMemoryBudget(caps={str(org): 0.0})
    cost = InMemoryCostLog()
    stub = StubProvider()
    # Tap into the global cache
    from omni.llm import _provider_cache
    _provider_cache["stub"] = stub
    calls_before = stub.calls_made
    try:
        call(ctx, "anything", provider="stub", budget=budget, cost_log=cost)
        assert False
    except BudgetExceeded:
        pass
    assert stub.calls_made == calls_before, "provider was called despite budget exceeded"
    assert cost.entries(org_id=org) == [], "cost log must be empty on budget reject"

@case("[CALL] cross-org budget isolation")
def t22():
    reset_for_tests()
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    ctx_a = make_ctx(org_id=org_a)
    ctx_b = make_ctx(org_id=org_b)
    budget = InMemoryBudget(caps={str(org_a): 0.0, str(org_b): 100.0})
    cost = InMemoryCostLog()
    # A is blocked
    try:
        call(ctx_a, "x", provider="stub", budget=budget, cost_log=cost)
        assert False
    except BudgetExceeded:
        pass
    # B is fine
    call(ctx_b, "x", provider="stub", budget=budget, cost_log=cost)
    assert cost.total_for(org_b) > 0
    assert cost.total_for(org_a) == 0.0

@case("[CALL] provider failure does NOT charge budget")
def t23():
    reset_for_tests()
    org = uuid.uuid4()
    ctx = make_ctx(org_id=org)
    budget = InMemoryBudget(caps={str(org): 100.0})
    cost = InMemoryCostLog()
    stub = StubProvider()
    stub.set_failure(LLMUnavailable("503"))
    from omni.llm import _provider_cache
    _provider_cache["stub"] = stub
    used_before = budget.used(org)
    try:
        call(ctx, "x", provider="stub", budget=budget, cost_log=cost)
        assert False
    except LLMUnavailable:
        pass
    assert budget.used(org) == used_before, "budget was charged despite provider failure"
    assert cost.entries(org_id=org) == [], "cost log must be empty on provider failure"

@case("[CALL] purpose attribution (search vs summary)")
def t24():
    reset_for_tests()
    org = uuid.uuid4(); ctx = make_ctx(org_id=org)
    budget = InMemoryBudget(caps={str(org): 100.0})
    cost = InMemoryCostLog()
    call(ctx, "x", provider="stub", purpose="search", budget=budget, cost_log=cost)
    call(ctx, "x", provider="stub", purpose="summary", budget=budget, cost_log=cost)
    call(ctx, "x", provider="stub", purpose="search", budget=budget, cost_log=cost)
    assert len(cost.entries(org_id=org, purpose="search")) == 2
    assert len(cost.entries(org_id=org, purpose="summary")) == 1


def main():
    p, fails = 0, []
    for d, fn in CASES:
        try:
            fn(); p += 1
            print(f"  PASS  {d}")
        except AssertionError as e:
            fails.append(d); print(f"  FAIL  {d}  -- {e}")
        except Exception as e:
            import traceback
            fails.append(d); print(f"  ERR   {d}  -- {type(e).__name__}: {e}")
            traceback.print_exc()
    print(f"\n{p}/{len(CASES)} LLM tests passed")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
