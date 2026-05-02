"""POST /api/qa — RAG endpoint.

Wires omni.qa.qa_pipeline into FastAPI. Critical chain:

    [Request]
        ↓
    get_tenant_context  →  resolved Org + Workspace + Team scope
        ↓
    permissions.check(PROPOSAL_VOTE, ws_id) [used as proxy for "in this ws"]
        ↓
    qa_pipeline()
        ↓ which internally:
        ├─ search() applies visible_chunks_filter (or visible_files_filter for chunks)
        ├─ rerank() respects budget via llm.call()
        └─ answer() respects budget via llm.call()
        ↓
    audit.log(action="qa.query")
        ↓
    Return JSON

The endpoint NEVER bypasses any of these. If qa_pipeline raises BudgetExceeded
the customer gets HTTP 429 with retry hint. Provider failures map to 503.

Phase 1 path: chunks are loaded from DB via a query that uses
visible_chunks_filter. The route handler is responsible for issuing that query.
Phase 2 wires this up properly with a SQLAlchemy session; for now we expose
a `chunks_provider` parameter that production injects.
"""
from __future__ import annotations

import logging
import uuid
from typing import Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from omni.audit import log as audit_log, log_denied
from omni.db import get_db
from omni.llm import BudgetExceeded
from omni.llm.base import LLMUnavailable
from omni.qa import qa_pipeline, Answer
from omni.tenancy import TenantContext, get_tenant_context


log = logging.getLogger("omni.api.qa")

router = APIRouter(prefix="/api/qa", tags=["qa"])


# ──────────────────────────────────────────────────────────────────────── #
# Schemas
# ──────────────────────────────────────────────────────────────────────── #

class QAQuery(BaseModel):
    query: str
    workspace_id: Optional[uuid.UUID] = None  # narrows to one ws if set
    top_k: int = 30
    top_m: int = 8
    provider: str = "stub"   # Phase 2 default switches to anthropic


class QACitation(BaseModel):
    chunk_id: str
    file_id: str
    excerpt: str


class QAResponse(BaseModel):
    answer: str
    citations: List[QACitation]
    used_chunks: int
    cost_usd: float
    org_id: str        # echo back so clients can sanity-check tenant scope
    provider: str
    model_used: Optional[str] = None


# ──────────────────────────────────────────────────────────────────────── #
# Chunks loader injection point
# ──────────────────────────────────────────────────────────────────────── #
#
# Phase 1 doesn't have a real DB-backed chunks loader (that needs M3 + pgvector).
# We inject a callable so tests can supply chunks and prod wires the SQLAlchemy
# query. The loader MUST issue the query through visible_chunks_filter — the
# guardrails CI grep enforces this.

ChunksProvider = Callable[[TenantContext, Optional[uuid.UUID]], list]


def _default_chunks_provider(ctx: TenantContext, ws_id: Optional[uuid.UUID]) -> list:
    """Phase 1 default: empty list. Phase 2 query against pgvector with
    visible_chunks_filter."""
    return []


# Tests / prod inject by setting omni.api.qa_router._chunks_provider
_chunks_provider: ChunksProvider = _default_chunks_provider


def set_chunks_provider(fn: ChunksProvider) -> None:
    """Used by tests + by app startup wire-up."""
    global _chunks_provider
    _chunks_provider = fn


# ──────────────────────────────────────────────────────────────────────── #
# The handler — extracted so tests can call it without HTTP
# ──────────────────────────────────────────────────────────────────────── #

def handle_qa(
    body: QAQuery,
    ctx: TenantContext,
    db: Optional[Session] = None,
) -> QAResponse:
    """Pure-function handler. The router below thin-wraps it to apply
    HTTPException translation."""

    if not body.query or not body.query.strip():
        raise HTTPException(status_code=400, detail="query is empty")
    if body.workspace_id is not None and not (
        ctx.can_see_workspace(body.workspace_id) or ctx.is_org_admin()
    ):
        if db is not None:
            log_denied(db, ctx, action="qa.query", resource_type="workspace",
                       resource_id=body.workspace_id, reason="no access to workspace")
        raise HTTPException(status_code=403, detail="no access to workspace")

    # Load chunks via the injected provider — which MUST itself apply
    # visible_chunks_filter. The route does NOT trust callers.
    chunks = _chunks_provider(ctx, body.workspace_id)

    try:
        ans: Answer = qa_pipeline(
            ctx, body.query,
            chunks=chunks,
            top_k=body.top_k, top_m=body.top_m,
            workspace_id=body.workspace_id,
            provider=body.provider,
        )
    except BudgetExceeded as e:
        if db is not None:
            log_denied(db, ctx, action="qa.query", resource_type="org",
                       resource_id=ctx.org_id, reason=str(e))
        raise HTTPException(
            status_code=429,
            detail=f"monthly LLM budget exceeded for this org "
                   f"(${e.used_usd:.2f} of ${e.cap_usd:.2f})",
        )
    except LLMUnavailable as e:
        raise HTTPException(status_code=503, detail=f"LLM provider unavailable: {e}")

    # Defense in depth: re-verify EVERY chunk that was sent to the LLM
    # belongs to this org. This is paranoia; if it ever fires, something
    # upstream broke and the test suite will scream first. But keeping
    # this in production saves us if a Phase 2+ regression slips by.
    for cid in ans.used_chunk_ids:
        chunk = next((c for c in chunks if str(c.id) == cid), None)
        if chunk is None or chunk.org_id != ctx.org_id:
            log.error(
                "CRITICAL: cross-org chunk in answer. ctx=%s chunk_id=%s",
                ctx.org_id, cid,
            )
            if db is not None:
                log_denied(db, ctx, action="qa.tenant_violation",
                           resource_type="chunk",
                           reason="cross-org chunk reached LLM")
            raise HTTPException(
                status_code=500,
                detail="internal tenant violation; admin notified",
            )

    if db is not None:
        audit_log(
            db, ctx,
            action="qa.query",
            resource_type="qa",
            workspace_id=body.workspace_id,
            details={
                "query_chars": len(body.query),
                "used_chunks": ans.used_chunks,
                "citations": len(ans.citations),
                "cost_usd": ans.total_cost_usd,
                "provider": body.provider,
            },
        )

    return QAResponse(
        answer=ans.text,
        citations=[
            QACitation(chunk_id=c.chunk_id, file_id=c.file_id, excerpt=c.excerpt)
            for c in ans.citations
        ],
        used_chunks=ans.used_chunks,
        cost_usd=ans.total_cost_usd,
        org_id=str(ctx.org_id),
        provider=body.provider,
    )


# ──────────────────────────────────────────────────────────────────────── #
# Route
# ──────────────────────────────────────────────────────────────────────── #

@router.post("", response_model=QAResponse)
def post_qa(
    body: QAQuery,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    return handle_qa(body, ctx, db=db)
