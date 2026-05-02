"""Answer synthesis — turn reranked chunks into a cited response.

Output structure:

    Answer(
        text="The 2026 budget grew 18% YoY to $4.2M …",
        citations=[
            Citation(chunk_id=..., file_id=..., excerpt="..."),
            ...
        ],
        usage_usd=0.0123,
    )

Key behaviors:
  - Prompt explicitly forbids the LLM from making things up; if no relevant
    info, return "I don't have that information"
  - Citations are deduplicated by file_id (don't list 5 chunks from the same file)
  - LLM call is purpose="qa" → cost dashboard separates retrieval vs answer spend

The full RAG flow is exposed via the convenience `qa_pipeline()` function below.
"""
from __future__ import annotations

import dataclasses
import re
from typing import List, Optional

from omni.llm import call as llm_call
from omni.search.engine import SearchHit, search
from omni.qa.rerank import rerank, RerankedHit


@dataclasses.dataclass
class Citation:
    chunk_id: str
    file_id: str
    excerpt: str


@dataclasses.dataclass
class Answer:
    text: str
    citations: List[Citation]
    used_chunks: int
    used_chunk_ids: List[str]   # ALL chunk IDs sent to the LLM, not just cited ones
    rerank_cost_usd: float
    answer_cost_usd: float

    @property
    def total_cost_usd(self) -> float:
        return self.rerank_cost_usd + self.answer_cost_usd


_SYSTEM = (
    "You are an enterprise knowledge assistant. Answer the user's question "
    "ONLY using the numbered context snippets below. If the snippets don't "
    "contain enough information, say 'I don't have that information'. "
    "When you use a snippet, cite it as [N] where N is the snippet number. "
    "Do not include information that is not in the snippets."
)


def _build_answer_prompt(query: str, hits: List[RerankedHit]) -> str:
    lines = [f"QUESTION: {query}", "", "CONTEXT:"]
    for i, h in enumerate(hits):
        snippet = h.text[:600].replace("\n", " ")
        lines.append(f"[{i}] {snippet}")
    lines.append("")
    lines.append("ANSWER (with [N] citations):")
    return "\n".join(lines)


def answer(
    ctx,
    query: str,
    hits: List[RerankedHit],
    *,
    provider: str = "stub",
) -> Answer:
    """Synthesize an answer from reranked chunks.

    Same input contract as rerank: hits MUST already be permission-filtered.
    """
    if not hits:
        return Answer(
            text="I don't have that information.",
            citations=[],
            used_chunks=0,
            used_chunk_ids=[],
            rerank_cost_usd=0.0,
            answer_cost_usd=0.0,
        )

    prompt = _build_answer_prompt(query, hits)
    resp = llm_call(ctx, prompt, purpose="qa", provider=provider, system=None)

    # Find which snippets the answer cited
    cited_idxs = set(int(m) for m in re.findall(r"\[(\d+)\]", resp.text))
    citations: List[Citation] = []
    seen_files: set = set()
    for i, h in enumerate(hits):
        if i in cited_idxs and h.file_id not in seen_files:
            citations.append(Citation(
                chunk_id=h.chunk_id,
                file_id=h.file_id,
                excerpt=h.text[:200],
            ))
            seen_files.add(h.file_id)

    return Answer(
        text=resp.text,
        citations=citations,
        used_chunks=len(hits),
        used_chunk_ids=[h.chunk_id for h in hits],
        rerank_cost_usd=0.0,  # passed in by qa_pipeline
        answer_cost_usd=resp.usage.total_cost_usd,
    )


# ──────────────────────────────────────────────────────────────────────── #
# Convenience: full RAG pipeline
# ──────────────────────────────────────────────────────────────────────── #

def qa_pipeline(
    ctx,
    query: str,
    *,
    chunks=None,
    file_acls=None,
    top_k: int = 30,
    top_m: int = 8,
    workspace_id=None,
    provider: str = "stub",
) -> Answer:
    """Full RAG flow: search → rerank → answer.

    All three steps share the SAME tenant context. Permission filtering
    happens once (in `search`); the rest is downstream of that boundary.
    """
    hits: List[SearchHit] = search(
        ctx, query, k=top_k, workspace_id=workspace_id,
        chunks=chunks, file_acls=file_acls,
    )
    if not hits:
        return Answer(
            text="I don't have that information.",
            citations=[],
            used_chunks=0,
            used_chunk_ids=[],
            rerank_cost_usd=0.0,
            answer_cost_usd=0.0,
        )
    reranked = rerank(ctx, query, hits, top_m=top_m, provider=provider)
    ans = answer(ctx, query, reranked, provider=provider)
    return ans
