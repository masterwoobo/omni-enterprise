# ADR-008 — Fuzz testing as primary security validation for tenant isolation

**Status:** Accepted · 2026-04-30

## Context

The single most important security property of Omni is "no cross-tenant data exposure." Failing this means losing every customer plus regulatory/legal exposure. The conventional approach is human-written unit tests for each known scenario plus quarterly external pen tests.

The risk with unit tests: we test only the cases we *thought of*. The risk with relying on pen testing: too late, too few iterations, too expensive.

## Decision

**Property-based fuzz testing is the primary CI validation** for tenant isolation. Three nested fuzzers, each running in CI on every PR:

| Layer | Fuzzer | Attacks/run | Property |
|---|---|---|---|
| File engine | `cross_tenant_fuzz.py` | 10,000 | `can_view_file` matches formal spec |
| Search | `search_fuzz.py` | 20,000 | `search()` results stay in caller's org |
| End-to-end | `test_e2e_pipeline.py` | 200×~5 | Every chunk fed to LLM stays in caller's org |

Total: > 30,000 attacks per CI run, completes in ~4 seconds.

Property-based: we generate random multi-tenant worlds (orgs, ws, teams, users with random scopes, files with random visibility/ACL/deleted, chunks for those files, ACL rows). Then we generate random `(user, target)` pairs and assert the engine matches the formal spec. We also include "adversarial" queries — where the attacker uses the *exact text* of a victim's chunk as their search query — proving similarity-based attacks don't bypass.

## Why this works

1. **Combinatorial coverage we can't reach manually.** The interaction space of (5 user roles × 4 visibility states × ACL grant patterns × 3 nested scopes × deleted flags × multi-org world layouts) is in the millions. Random sampling 30k+ of those per build pushes us through real edge cases.
2. **Adversarial properties.** "User A asks a question containing User B's secret exact text" is a class of attack a human reviewer would not write — but the property test catches the entire class.
3. **Cheap.** 4 seconds in CI vs hours of human review. Runs every PR rather than every quarter.
4. **Regression-resistant.** A future change that adds a "smart fast-path" that breaks isolation gets caught before it merges.

## Why this is not enough on its own

Fuzzing covers the cases we know how to express. It doesn't cover:

- Bugs outside the engine — e.g. an SQL injection that bypasses the predicate altogether
- Network/infrastructure attacks
- Compromised credentials
- Side-channel timing analysis
- Phase 2 features we haven't fuzzed yet

So fuzz is **additive**, not a replacement for: static analysis (ruff/mypy/bandit), dependency scanning, container scanning, external pen tests every six months, and the SOC 2 controls catalog.

## Consequences

- CI workflow `test.yml` runs all three fuzzers on every PR
- Fuzz violation = build failure = no merge
- Each fuzz run prints its random seed so any failure is reproducible
- New tenant-affecting features (Phase 2/3) MUST extend the relevant fuzzer before merge — codified in PR template
- Quarterly: bump fuzz iteration counts and re-run with fresh seed; results filed under SOC 2 evidence
- External pen testers receive the fuzz reports as starting context so they focus on what fuzz can't reach
