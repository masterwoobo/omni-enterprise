# ADR-005 — Three-state visibility (private / team / ws) instead of full RBAC

**Status:** Accepted · 2026-04-30

## Context

Existing enterprise tools default to one of two extremes: Google Drive—style "share with anyone you can name" (granular, but cognitively expensive at scale), or strict RBAC trees with admin-defined roles per resource (rigid, painful to onboard). We need something that fits "10 to 500 employees, mostly trust each other but have legitimate confidentiality needs."

## Decision

Files have one of three visibility states:

```
private  ── only owner sees
team     ── owner + everyone in `team_id` sees
ws       ── everyone in the workspace sees
```

Plus an additive `file_acls` row layer for case-by-case grants (e.g., "share with our outside lawyer for this matter only").

We do **not** ship: arbitrary role hierarchies, attribute-based access control rules, file-system-style ACL inheritance, time-bound default-revocation, or visibility groups beyond Team and Workspace.

## Why this works

1. **Three states match how teams actually think.** "It's mine," "It's our team's," "It's the company's." Most files cleanly belong to one of those buckets; the cases that need granularity get a per-user ACL row.
2. **Org admin scope is the safety valve.** The 3% of edge cases ACLs can't express are addressed by Org Admin's full-org visibility within their own org. (Never across orgs — see ADR-008.)
3. **Predicate is small and auditable.** `visible_files_filter` fits on one screen and has 7 invariants we grep for in CI. ABAC predicates would be 10× larger and more brittle.
4. **Downstream simplification.** `file_chunks` denormalize five columns (ADR-006); with full RBAC we'd denormalize a dozen.

## What we trade away

- A finance team that wants "everyone in finance can see all finance files unless tagged 'partner-meeting'" needs a workaround (separate workspace + careful tagging). Acceptable since this pattern is rare; we can address it in Phase 3 with a "label-based denial list" feature.
- Cross-team folders (e.g., "Engineering + Product can both see this") are modeled by ACL rows, which scale to ~50 grantees per file. Beyond that we add a workspace.

## Consequences

- Permission engine has 5 cases: org-admin / owner / ws-vis / team-vis / ACL — total cyclomatic complexity ~12
- `cross_tenant_fuzz.py` enumerates the full state space; 30k attacks confirm boundary holds
- Trust Center promise "least-privilege defaults" maps to: default visibility=private, set per-Org by Admin
- If a customer truly demands ABAC, we ship Omni Enterprise with a policy plugin point (Phase 3+)
