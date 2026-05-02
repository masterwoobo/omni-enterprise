"""LLM-based reranker.

Takes top-K results from vector search, asks the LLM to score relevance,
returns top-M (M ≤ K) sorted by LLM score with vector score as fallback.

Phase 1 implementation uses a deterministic stub LLM, so output is
reproducible. The scoring function is deliberately simple — extracts
keyword overlap from the LLM response. Phase 2 swaps to a structured-output
LLM call.

Cost attribution: every rerank call passes `purpose="rerank"` so the
customer dashboard can split spend (search vs rerank vs qa).
"""
from __future__ import annotations

import dataclasses
import re
from typing import List

from omni.llm import call as llm_call
from omni.search.engine import SearchHit


@dataclasses.dataclass
class RerankedHit:
    chunk_id: str       # uuid str
    file_id: str
    text: str
    vector_score: float
    llm_score: float
    final_score: float


def _build_prompt(query: str, hits: List[SearchHit]) -> str:
    """Compact prompt: query + numbered chunks."""
    lines = [f"QUERY: {query}", "", "CANDIDATES:"]
    for i, h in enumerate(hits):
        # Truncate to keep token usage predictable
        snippet = h.text[:400].replace("\n", " ")
        lines.append(f"[{i}] {snippet}")
    lines.append("")
    lines.append(
        "For each candidate, judge relevance to the query 0-10. "
        "Return one line per candidate as `INDEX:SCORE`."
    )
    return "\n".join(lines)


_SCORE_RE = re.compile(r"\b(\d+)\s*[:=]\s*(\d+(?:\.\d+)?)")


def _parse_scores(response_text: str, n_candidates: int) -> List[float]:
    """Extract per-candidate scores from LLM output.

    Lenient parser: looks for `INDEX:SCORE` patterns. Missing indices get a
    default 0.0 (so they fall behind). Out-of-range indices are ignored.
    """
    scores = [0.0] * n_candidates
    for m in _SCORE_RE.finditer(response_text):
        idx = int(m.group(1))
        score = float(m.group(2))
        if 0 <= idx < n_candidates:
            scores[idx] = max(0.0, min(10.0, score))
    return scores


def rerank(
    ctx,
    query: str,
    hits: List[SearchHit],
    *,
    top_m: int = 10,
    provider: str = "stub",
) -> List[RerankedHit]:
    """Rerank `hits` via LLM and return top-M.

    Inherits permission boundary by construction: callers MUST have already
    filtered through `omni.search.search()` (which enforces
    visible_chunks_filter). This function does NOT re-check permissions —
    it would be redundant if the input is correct, and dangerous if it
    masked a missing upstream check. The contract is "input is already filtered".
    """
    if not hits:
        return []

    prompt = _build_prompt(query, hits)
    resp = llm_call(ctx, prompt, purpose="rerank", provider=provider)
    llm_scores = _parse_scores(resp.text, len(hits))

    out: List[RerankedHit] = []
    for h, llm_s in zip(hits, llm_scores):
        # Final score: 70% LLM, 30% vector. LLM judgment dominates but
        # vector breaks ties.
        final = 0.7 * (llm_s / 10.0) + 0.3 * h.score
        out.append(RerankedHit(
            chunk_id=str(h.chunk_id),
            file_id=str(h.file_id),
            text=h.text,
            vector_score=h.score,
            llm_score=llm_s,
            final_score=final,
        ))

    out.sort(key=lambda r: r.final_score, reverse=True)
    return out[:top_m]
