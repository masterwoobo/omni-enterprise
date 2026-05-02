# ADR-002 — FastAPI over Litestar / Starlette / Django REST

**Status:** Accepted · 2026-04-30

## Context

We need a Python web framework for the API tier. Candidates: FastAPI, Litestar, raw Starlette, Django REST Framework, Flask.

## Decision

**FastAPI.**

## Why

1. **Dependency injection model.** `Depends(get_tenant_context)` fits our threat model — every request resolves its tenant scope through one chokepoint. Manual middleware would be more error-prone and easier to bypass for one route.
2. **OpenAPI auto-generation.** Customers integrating with our API get a real spec for free. Trust Center promises an API doc; FastAPI generates it.
3. **Pydantic v2 integration.** Request validation lives in the schema, not in handler code. Smaller blast radius for input attacks.
4. **Atlas precedent.** Atlas (the personal version) is FastAPI; Omni reuses 60-70% of Atlas backend. Switching frameworks would erase that re-use.
5. **Hiring.** FastAPI is the dominant choice in Python API roles. We hire faster.

## Why not the alternatives

- **Litestar:** smaller community; we'd be the bug-finder for our own stack. Performance edge isn't material at PoC scale.
- **Starlette:** lower-level. We'd reimplement DI and serialization. Saves 0 lines for us, costs many.
- **Django REST:** good for CRUD over models, awkward for our streaming uploads + RAG endpoints. Heavyweight for our needs.
- **Flask:** no native async, no first-class typing, no openapi. A 2018 choice in a 2026 system.

## Consequences

- Workers default to `uvicorn` with `--workers` set per CPU count
- Async route handlers are allowed but **not required**; the permission engine and search are CPU-bound enough that sync handlers + thread pool work fine until we benchmark otherwise
- Test harness uses FastAPI TestClient; for unit tests we extract pure-function `handle_*` from each router (see `qa_router.handle_qa`)
