# Architecture Decision Records — Omni

What an ADR is: a short, durable explanation of one architectural choice — what we picked, what we rejected, and why. ADRs are write-once-read-many; they help future engineers (or auditors) understand the system without spelunking commit history or asking the original author.

Format follows Michael Nygard's classic template, slightly compressed.

## Index

| ID | Title | Status |
|---|---|---|
| [ADR-001](ADR-001-pgvector-over-qdrant.md) | Use pgvector, not Qdrant | Accepted |
| [ADR-002](ADR-002-fastapi-over-litestar.md) | FastAPI over Litestar / Starlette | Accepted |
| [ADR-003](ADR-003-jwt-over-sessions.md) | JWT-based auth | Accepted (Phase 1) |
| [ADR-004](ADR-004-anthropic-default.md) | Anthropic as default LLM provider | Accepted |
| [ADR-005](ADR-005-three-state-visibility.md) | Three-state visibility instead of full RBAC | Accepted |
| [ADR-006](ADR-006-denormalize-chunk-permissions.md) | Denormalize permission columns onto file_chunks | Accepted |
| [ADR-007](ADR-007-eager-budget-check.md) | Budget check happens before provider call, not after | Accepted |
| [ADR-008](ADR-008-fuzz-as-primary-security.md) | Fuzz testing as primary security validation | Accepted |

## How to add a new ADR

```bash
# Pick the next number; copy template
cp ADR-template.md ADR-009-your-decision.md
# Edit; commit; link from this index.
```

Don't edit accepted ADRs in place to change their content. If we change our minds, write a new ADR that **supersedes** the old one and link both.
