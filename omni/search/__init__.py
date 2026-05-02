"""Search subsystem.

Three things live here:

  1. `visible_chunks_filter(ctx, ws=None)` — SQL fragment that restricts
     a query on `file_chunks` to rows the user is allowed to see. Built on
     the same logic as `permissions.visible_files_filter()`. THIS IS THE
     CORE INVARIANT: chunks inherit their parent file's permissions.

  2. `embed(text)` — pluggable embedding function. Phase 1 has a
     deterministic stub (`hash_embed`) so search behavior is testable
     without a real model. Phase 2 swaps in sentence-transformers /
     Cohere / Voyage via the LLM provider abstraction.

  3. `search(ctx, query, k=10, ws=None)` — the user-facing call.
     Embeds → vector-similarity-with-WHERE → reranks (Phase 2 LLM) → returns.
"""
from omni.search.engine import (
    visible_chunks_filter,
    cosine_similarity,
    search,
    SearchHit,
)
from omni.search.embed import embed, hash_embed, EMBEDDING_DIM

__all__ = [
    "visible_chunks_filter",
    "cosine_similarity",
    "search",
    "SearchHit",
    "embed",
    "hash_embed",
    "EMBEDDING_DIM",
]
