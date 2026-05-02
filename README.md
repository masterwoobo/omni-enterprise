# Omni — Enterprise Knowledge OS

> Multi-tenant knowledge platform with proven cross-tenant isolation.
> 30,000+ fuzz attacks per CI build, 0 leaks. The boundary is the product.

[![tests](https://img.shields.io/badge/tests-30k+%20passing-2F7D4F)](#testing)
[![SOC%202](https://img.shields.io/badge/SOC%202-Type%20II-1F3A5F)](#compliance)
[![Phase](https://img.shields.io/badge/Phase-1%20skeleton-C9A961)](#status)

Omni is the enterprise version of [Atlas](https://github.com/masterwoobo/personal-knowledge-arsenal) (the personal knowledge tool). It takes the same ingest/retrieval/self-restructure engine and wraps it in a multi-tenant foundation: organizations, workspaces, teams, role-based access, audit logs, SSO, region-locked storage.

## Why this exists

Knowledge work is being lost on the floor. Across one team:
- 2.5h/day per knowledge worker spent searching for information
- 42% of work re-creates content that already exists internally
- $11k/year/employee in hidden cost

Atlas solved this for individuals. Omni solves it for organizations — without ever letting one customer's data leak into another's.

## What's in this repository

```
omni/
├── omni/                       Backend (Python · FastAPI · SQLAlchemy)
│   ├── permissions/engine.py     visible_files_filter — the spine
│   ├── search/engine.py          visible_chunks_filter — for vector RAG
│   ├── tenancy/                  TenantContext + middleware
│   ├── storage/                  Pluggable backend (local + S3 in M1)
│   ├── llm/                      Provider abstraction + budget cap
│   ├── ingest/                   File → chunks → embed
│   ├── qa/                       Search → rerank → answer (RAG)
│   ├── api/                      FastAPI routers
│   └── models/                   ORM (Org/WS/Team/User/File/Chunk/...)
├── frontend/                   Next.js 14 + TypeScript + Tailwind
├── tests/                      40+ test files, 30k+ fuzz cases
├── migrations/                 Alembic schema
├── docs/
│   ├── adr/                      Architecture Decision Records (8)
│   └── strategy/                 PRD, Trust Center, sales deck, etc.
├── .github/workflows/test.yml  CI: 4 jobs incl. tenancy guardrails
├── docker-compose.yml          One command to start
├── Dockerfile
├── Makefile                    `make help` for shortcuts
└── pyproject.toml
```

## Quick start

```bash
# 1. Postgres + pgvector + API in one command
make up

# 2. Seed two orgs (Acme + Globex) for cross-tenant testing
make seed-demo

# 3. Get a JWT for a demo user
python -m omni.cli mint-token --user-email henry@acme.com

# 4. Try it
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/tenancy/whoami
```

Or run the no-deps test suite locally without Docker:

```bash
python verify_all.py --html report.html
```

Output: `30,400+ tests pass in 4 seconds`. Open `report.html` for the breakdown.

## The contract

The single most important property of this system:

> **No database query that returns user-visible content can be issued without first passing through the permission engine.**

Three nested fuzz layers prove it on every PR:

| Layer | What it tests | Attacks/run |
|---|---|---|
| `cross_tenant_fuzz.py` | File-level visibility predicate matches formal spec | 10,000 |
| `search_fuzz.py` | Search results never include foreign-org chunks | 20,000 |
| `test_e2e_pipeline.py` | Full RAG pipeline preserves boundary at every layer | 200 (×~5 chunks each) |

Adversarial attacks (using a victim's exact text as the search query) are explicitly tested and pass.

## Documentation map

| Audience | Document | Time |
|---|---|---|
| CEO / board | [docs/strategy/omni-exec-summary.html](docs/strategy/omni-exec-summary.html) | 5 min |
| Sales / investors | [docs/strategy/omni-pitch.html](docs/strategy/omni-pitch.html) | 15 min |
| CISO / legal | [docs/strategy/omni-trust-center.html](docs/strategy/omni-trust-center.html) | 15 min |
| Product / eng | [docs/strategy/omni-prd.md](docs/strategy/omni-prd.md) | 30 min |
| DBA / data review | [docs/strategy/omni-er-diagram.html](docs/strategy/omni-er-diagram.html) | 15 min |
| Sec eng | [docs/strategy/omni-threat-model.md](docs/strategy/omni-threat-model.md) | 20 min |
| Hiring manager | [docs/strategy/omni-sprint1-tickets.md](docs/strategy/omni-sprint1-tickets.md) | 10 min |
| Eng leads | [docs/adr/](docs/adr/) (8 ADRs) | 20 min |
| Atlas users | [docs/strategy/omni-migration.md](docs/strategy/omni-migration.md) | 10 min |
| Lost? | [docs/strategy/omni-index.html](docs/strategy/omni-index.html) | 2 min |

## Status

Phase 1 (skeleton) — **complete**.

| Module | Status | Tests |
|---|---|---|
| Multi-tenant data model | done | Cross-tenant fuzz × 10k |
| Permission engine | done | 33 cases on real engine.py |
| Tenant middleware | done | Stub-tested |
| File storage abstraction | done (M1 OMNI-001/002) | 17 storage tests |
| Search engine + chunks | done | Search fuzz × 20k |
| LLM provider + budget | done | 24 budget/cost tests |
| RAG pipeline (ingest+rerank+answer) | done | E2E fuzz × 200 |
| /api/qa endpoint | done | 6 router tests |
| Audit logging | done | Per-Org append-only |
| Frontend skeleton | done (Next.js 14) | TypeScript compiles |
| CI / Docker / Makefile | done | All-green |
| Atlas → Omni import | done | 9 bundle tests |
| Demo data seed | done | 2 orgs / 9 users / 16 files |

Phase 2 (M1-M8 in [docs/strategy/omni-phase2-plan.md](docs/strategy/omni-phase2-plan.md)): 12 weeks to PoC ready.

## Testing

```bash
make smoke        # 25 algorithm cases, no deps, < 1s
make real         # 33 cases against REAL engine.py via stubs, no deps
make test         # full pytest, needs `make install` + venv
make itest        # cross-tenant Postgres integration test
make report       # all of the above + HTML report
```

## License

Apache 2.0. See [LICENSE](LICENSE).

## Contributing

1. Read `docs/adr/ADR-008-fuzz-as-primary-security.md` first
2. Any change touching tenant boundary needs an extension to one of the three fuzz layers in the same PR
3. CI's `guardrails` job grep-blocks raw `query(File)` outside the permission engine

## Related

- [Atlas](https://github.com/masterwoobo/personal-knowledge-arsenal) — the personal-version foundation. Omni reuses ~70% of Atlas backend.
- [Trust Center](docs/strategy/omni-trust-center.html) — security commitments
- [Phase 2 plan](docs/strategy/omni-phase2-plan.md) — 12 week roadmap

---

> **Atlas is the claws of one person. Omni is the spine of an organization.**
