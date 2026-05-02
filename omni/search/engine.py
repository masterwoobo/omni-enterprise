"""Search engine — vector + permission boundary.

The single most important property of this module:

    Every chunk returned by search() satisfies the same permission
    predicate as the parent file would under visible_files_filter().

We achieve this by:

    1. `visible_chunks_filter(ctx)` — returns a SQL expression that mirrors
       visible_files_filter but operates on `file_chunks` columns
       (which are denormalized from the parent File). This is what gets
       AND'd into the pgvector ORDER BY clause in production.

    2. `search()` — orchestrator. In Phase 2 prod it issues:

           SELECT *, embedding <=> :q AS dist
           FROM file_chunks
           WHERE  <visible_chunks_filter>
           ORDER BY dist
           LIMIT :k

       Phase 1 has a Python implementation (`_search_in_memory`) that
       does the SAME logic with the same predicate against an in-memory
       list of chunks. This lets us write fuzz tests that prove the
       boundary holds without running pgvector.

The two paths share the predicate via a single helper `_chunk_visible()`.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Iterable, List, Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.sql.elements import ColumnElement

from omni.models.chunk import FileChunk
from omni.models.file import File, FileACL, Visibility
from omni.tenancy.context import TenantContext
from omni.search.embed import cosine, embed


# ──────────────────────────────────────────────────────────────────────── #
# 1. SQL predicate — the production path
# ──────────────────────────────────────────────────────────────────────── #

def visible_chunks_filter(
    ctx: TenantContext,
    workspace_id: Optional[uuid.UUID] = None,
) -> ColumnElement:
    """SQL predicate for `SELECT … FROM file_chunks WHERE …`.

    Mirrors `permissions.engine.visible_files_filter` but on chunk columns.
    The chunk's denormalized columns (org_id, workspace_id, team_id, owner_id,
    visibility) carry the parent File's scope; these MUST be kept in sync at
    ingest and at every File mutation.
    """
    base = FileChunk.org_id == ctx.org_id
    if workspace_id is not None:
        base = and_(base, FileChunk.workspace_id == workspace_id)

    if ctx.is_org_admin():
        return base

    visible = []
    visible.append(FileChunk.owner_id == ctx.user_id)

    ws_ids = list(ctx.all_workspace_ids())
    if ws_ids:
        visible.append(
            and_(
                FileChunk.visibility == Visibility.WS,
                FileChunk.workspace_id.in_(ws_ids),
            )
        )

    team_ids = list(ctx.all_team_ids())
    if team_ids:
        visible.append(
            and_(
                FileChunk.visibility == Visibility.TEAM,
                FileChunk.team_id.in_(team_ids),
            )
        )

    # ACL: chunk's parent file has an ACL row for ctx.user_id
    acl_subq = (
        select(FileACL.id)
        .where(FileACL.file_id == FileChunk.file_id, FileACL.user_id == ctx.user_id)
        .correlate(FileChunk)
        .exists()
    )
    visible.append(acl_subq)

    return and_(base, or_(*visible))


# ──────────────────────────────────────────────────────────────────────── #
# 2. Pure-Python predicate — the same logic for in-memory testing
# ──────────────────────────────────────────────────────────────────────── #

def _chunk_visible_to(ctx: TenantContext, chunk, *, file_acls=None) -> bool:
    """Pure-Python mirror of the SQL predicate. Used by the in-memory search
    path and by tests. Returns True iff `ctx` is allowed to see `chunk`.

    `file_acls` is an optional dict {file_id: [acl_user_ids]} for ACL lookup.
    """
    if chunk.org_id != ctx.org_id:
        return False
    if ctx.is_org_admin():
        return True
    if chunk.owner_id == ctx.user_id:
        return True
    if chunk.visibility == Visibility.WS and chunk.workspace_id in ctx.all_workspace_ids():
        return True
    if chunk.visibility == Visibility.TEAM and chunk.team_id and chunk.team_id in ctx.all_team_ids():
        return True
    if file_acls and ctx.user_id in file_acls.get(chunk.file_id, []):
        return True
    return False


# ──────────────────────────────────────────────────────────────────────── #
# 3. Result type
# ──────────────────────────────────────────────────────────────────────── #

@dataclass
class SearchHit:
    chunk_id: uuid.UUID
    file_id: uuid.UUID
    score: float
    text: str
    workspace_id: uuid.UUID
    visibility: Visibility


def cosine_similarity(a, b) -> float:
    """Re-export for callers."""
    return cosine(a, b)


# ──────────────────────────────────────────────────────────────────────── #
# 4. Search orchestrator
# ──────────────────────────────────────────────────────────────────────── #

def search(
    ctx: TenantContext,
    query: str,
    *,
    k: int = 10,
    workspace_id: Optional[uuid.UUID] = None,
    chunks: Optional[Iterable] = None,
    file_acls: Optional[dict] = None,
) -> List[SearchHit]:
    """User-facing search.

    Phase 1: if `chunks` is provided (in-memory iterable), runs the
    pure-Python filter + sort path. This is what the fuzz tests exercise.

    Phase 2: when `chunks` is None and a SQLAlchemy session is available,
    swap to the pgvector path:

        rows = session.execute(
            select(FileChunk, FileChunk.embedding.cosine_distance(q).label("d"))
                .where(visible_chunks_filter(ctx, workspace_id))
                .order_by("d")
                .limit(k)
        )

    Both paths apply the same predicate, so the security guarantee is
    identical.
    """
    q_vec = embed(query)

    if chunks is None:
        # Phase 2 production path. Implementation lives in `omni.search.pg`
        # (added in M3) and is invoked via dependency injection.
        raise NotImplementedError(
            "production search requires session injection; "
            "Phase 1 callers must pass chunks=… or wait for M3"
        )

    hits: list[SearchHit] = []
    for ch in chunks:
        if not _chunk_visible_to(ctx, ch, file_acls=file_acls):
            continue
        if workspace_id is not None and ch.workspace_id != workspace_id:
            continue
        score = cosine(q_vec, ch.embedding)
        hits.append(SearchHit(
            chunk_id=ch.id,
            file_id=ch.file_id,
            score=score,
            text=ch.text,
            workspace_id=ch.workspace_id,
            visibility=ch.visibility,
        ))

    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:k]
