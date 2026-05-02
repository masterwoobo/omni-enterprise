# ADR-006 — Denormalize permission columns onto `file_chunks`

**Status:** Accepted · 2026-04-30

## Context

Chunks inherit their parent file's permission scope (org_id, workspace_id, team_id, owner_id, visibility). Vector search filters by these. Two designs:

**A) Normalized.** chunks → file_id (FK) → permission columns on `files` table. Search joins.

**B) Denormalized.** chunks carry their own copy of the 5 permission columns. Search uses chunk columns directly, no join.

## Decision

**Option B (denormalized).** Chunks own the 5 permission columns; ingest pipeline copies them from the parent File at chunk-creation time.

## Why

1. **pgvector ANN performance.** IVFFlat / HNSW only filter by columns on the same row. Joining `file_chunks` to `files` for the WHERE clause forces a post-filter scan, slashing throughput. Denormalization keeps the filter in the index path.
2. **Index selectivity.** `(org_id, visibility, workspace_id)` is highly selective for tenant-scoped queries. Putting it on `file_chunks` lets us build a covering index that knocks 95%+ of irrelevant rows out before similarity scoring.
3. **Simpler `visible_chunks_filter`.** It mirrors `visible_files_filter` line-for-line because the column names match. One semantic, two locations.

## What we accept (and how we handle it)

**The big risk:** chunks drift from their parent file. If someone changes a file's visibility but doesn't cascade to its chunks, search returns stale-permission results — a leak.

**Mitigations:**

1. The ingest pipeline (`omni/ingest/pipeline.py:_build_chunk`) is the **only** place chunk permission columns are set. It reads from the parent File. Comment says "INHERITED — DO NOT OVERRIDE" so future contributors get a hint.
2. A `cascade_visibility_to_chunks(file_id)` helper (Phase 2 OMNI-CHUNK-005) updates all chunks atomically when a file's visibility changes. Wraps in a single transaction.
3. CI guardrail will grep for any `chunk.visibility =` assignment outside `pipeline.py`. Fails the build if found.
4. Search-fuzz test (`search_fuzz.py`) randomly mutates files and chunks and asserts the boundary holds. 20k attacks in ~3s.

**The smaller cost:** 5 extra UUIDs per chunk row (~80 bytes). At 1M chunks that's 80MB; trivially small vs the embedding column itself (3-4 KB per chunk).

## Consequences

- Schema migration includes 4 indexes on chunk denorm cols (see `omni/models/chunk.py`)
- Ingest pipeline has the inheritance comment + property tests prove inheritance
- `cascade_visibility_to_chunks` is mandatory for any path that mutates `File.visibility`, `File.team_id`, or `File.workspace_id` (latter two require admin and don't happen often)
- Future "soft-delete a file" must ALSO mark its chunks as deleted (or join filter must include `deleted_at IS NULL` on the chunk side too — Phase 2 decision)
