"""Question answering — the user-facing RAG entry point.

Pipeline:
    query → search (top-K) → rerank (LLM, top-M) → answer (LLM, with citations)

Each LLM call:
  - Goes through omni.llm.call() which checks budget + records cost
  - Has its own `purpose` field so customer dashboards can split spend
    by retrieve / rerank / qa

Cross-tenant guarantee inherited from omni.search.search() — chunks that
make it into the rerank/answer prompts are already filtered by
visible_chunks_filter. The QA layer adds NO new ways to bypass.
"""
from omni.qa.rerank import rerank, RerankedHit
from omni.qa.answer import answer, Answer, Citation, qa_pipeline

__all__ = ["rerank", "RerankedHit", "answer", "Answer", "Citation", "qa_pipeline"]
