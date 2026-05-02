# ADR-001 — Use pgvector, not Qdrant (Phase 2 starting point)

**Status:** Accepted · 2026-04-30

## Context

We need vector search over file_chunks for RAG. The shortlist is pgvector (Postgres extension), Qdrant (purpose-built vector DB), and Weaviate. Phase 2 PoC clients will be ≤ 50 users with ≤ 1M chunks.

## Decision

Use **pgvector** as the Phase 2 default. Qdrant becomes an option in Phase 3 if a client demonstrates a workload pgvector can't handle.

## Why pgvector wins for Phase 2

1. **One database to operate.** Postgres already runs in every Omni deployment for the multi-tenant data model. Adding pgvector is a CREATE EXTENSION, not a new piece of infrastructure with its own backup, monitoring, HA story.
2. **Permission filter composition.** Our core invariant is `visible_chunks_filter()` AND'd into every vector query. With pgvector this is a normal `WHERE` clause. With Qdrant it's a separately-maintained payload filter that can drift from the SQL truth — exactly the kind of split-brain that leaks data.
3. **Transactional consistency.** Chunk + permission row updates land in the same transaction. With Qdrant you eventually-consistent sync.
4. **Migration cost.** If we later need Qdrant, we re-embed and re-index the same chunks — not a data-model change.

## What we give up

- 2-5× lower throughput at the > 10M chunks scale (per published pgvector vs Qdrant benchmarks)
- HNSW only since pg17 / pgvector 0.7+; older Postgres force IVFFlat
- No on-the-fly index quantization tricks Qdrant offers

## Trigger to revisit

- Any single org reaches > 5M chunks
- Search p95 latency > 2s after IVFFlat tuning
- Customer demands a vector-first DB by name

## Consequences

- Schema migrations must include `CREATE EXTENSION vector` (already in `migrations/versions/001_initial.py`)
- Phase 2 M3 ticket OMNI-M3-002 builds the IVFFlat index sized 4×sqrt(N) lists
- Hosted Cloud customers pin to Postgres 16+ to ensure pgvector 0.7 features
- ER diagram and Trust Center data-flow diagram both reflect pgvector
