"""Sliding-window text chunker.

Phase 1 design constraints:
  - Pure Python, stdlib only — runnable in CI without ML deps
  - Deterministic: same input → same chunks (stable across runs)
  - Boundary-aware: prefer to break on paragraph > sentence > word > char
  - Configurable overlap to keep retrieval recall high

Phase 2 will add token-aware chunking via the embedding model's tokenizer.
For Phase 1 we approximate tokens as `len(text) // 4` so behaviour is testable.

Reasonable defaults: ~1500 char chunks, ~200 char overlap. Tunable per
file type at ingest time (Atlas's per-format presets land in Phase 2).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


# Boundary preference order — first match wins.
# Patterns split AT the boundary (the boundary char goes with the LEFT side).
_PARAGRAPH = re.compile(r"\n\s*\n")          # blank-line paragraph break
_SENTENCE = re.compile(r"(?<=[.!?。！？])\s")  # end of sentence + whitespace
_WORD = re.compile(r"\s+")


@dataclass(frozen=True)
class ChunkSpec:
    """Output of the chunker for one chunk.

    `position` is monotonically increasing 0-indexed within the source.
    `start` and `end` are character offsets into the original text so a
    UI can show "chunk 5 from char 1234 to 1567" for citations.
    """
    text: str
    position: int
    start: int
    end: int


def _approx_tokens(s: str) -> int:
    return max(1, len(s) // 4)


def chunk_text(
    text: str,
    *,
    max_chars: int = 1500,
    overlap_chars: int = 200,
) -> list[ChunkSpec]:
    """Split `text` into overlapping chunks of ≤ max_chars.

    Strategy:
      1. Walk forward in chunks of max_chars
      2. At each step, find the LATEST natural boundary in the last
         (max_chars - overlap_chars, max_chars] window
      3. Cut there, advance past it minus overlap_chars
      4. Repeat until end of text

    The first chunk always starts at 0; the last always ends at len(text).
    Empty text → empty list. Very short text (≤ max_chars) → single chunk.
    """
    if not isinstance(text, str):
        raise TypeError("text must be str")
    if max_chars <= 0:
        raise ValueError("max_chars must be > 0")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("0 <= overlap_chars < max_chars required")

    if not text:
        return []
    if len(text) <= max_chars:
        return [ChunkSpec(text=text, position=0, start=0, end=len(text))]

    chunks: list[ChunkSpec] = []
    pos = 0
    cursor = 0

    while cursor < len(text):
        end = cursor + max_chars
        if end >= len(text):
            chunk = text[cursor:]
            if chunk.strip():
                chunks.append(ChunkSpec(
                    text=chunk, position=pos, start=cursor, end=len(text),
                ))
            break

        # Find the best boundary in the trailing window
        window_start = cursor + max_chars - overlap_chars
        window = text[window_start:end]
        cut_in_window = _find_best_boundary(window)
        if cut_in_window is None:
            # No natural boundary — hard cut
            cut = end
        else:
            cut = window_start + cut_in_window

        chunk = text[cursor:cut]
        if chunk.strip():
            chunks.append(ChunkSpec(text=chunk, position=pos, start=cursor, end=cut))
            pos += 1

        # Advance past the cut, leaving an overlap
        next_cursor = cut - overlap_chars
        if next_cursor <= cursor:
            # Pathological case — force progress
            next_cursor = cut
        cursor = next_cursor

    return chunks


def _find_best_boundary(window: str) -> int | None:
    """Find the position of the latest preferred boundary in `window`.

    Returns the index AFTER the boundary, so cutting at that index keeps
    the boundary char(s) with the left chunk.
    """
    # 1. Paragraph break
    matches = list(_PARAGRAPH.finditer(window))
    if matches:
        return matches[-1].end()

    # 2. Sentence end
    matches = list(_SENTENCE.finditer(window))
    if matches:
        return matches[-1].end()

    # 3. Whitespace word boundary
    matches = list(_WORD.finditer(window))
    if matches:
        return matches[-1].end()

    return None


# ──────────────────────────────────────────────────────────────────────── #
# Convenience helpers used by the ingest pipeline
# ──────────────────────────────────────────────────────────────────────── #

def estimated_total_tokens(text: str) -> int:
    """Rough estimate to decide if a single LLM call is feasible."""
    return _approx_tokens(text)
