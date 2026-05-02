"""Embedding functions.

Phase 1 ships a deterministic stub `hash_embed` so search semantics can be
tested without loading a real model. The math is:

  - Take SHA256(text) bytes
  - Map them to floats in [-1, 1]
  - Pad/truncate to EMBEDDING_DIM
  - L2-normalize so cosine similarity == dot product

This isn't semantically meaningful — same text → same embedding, different
text → different embedding. But that's exactly what we need for testing the
permission boundary. Real semantics arrive in Phase 2 via:

    from sentence_transformers import SentenceTransformer
    _model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
    def embed(text): return _model.encode(text, normalize_embeddings=True)
"""
from __future__ import annotations

import hashlib
import math
from typing import Sequence


EMBEDDING_DIM = 64  # small for fast Phase-1 testing; Phase 2 = 384 / 768 / 1024


def hash_embed(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic test-only embedding. Same text → same vector."""
    if not isinstance(text, str):
        raise TypeError("text must be str")

    # Generate dim*4 bytes of pseudo-random data seeded by the text
    needed = dim * 4
    out: bytearray = bytearray()
    counter = 0
    while len(out) < needed:
        h = hashlib.sha256(f"{text}::{counter}".encode("utf-8")).digest()
        out.extend(h)
        counter += 1

    # Take pairs of bytes, map to [-1, 1]
    vec: list[float] = []
    for i in range(dim):
        b0, b1 = out[2 * i], out[2 * i + 1]
        v = ((b0 << 8) | b1) / 65535.0  # → [0, 1]
        vec.append(2 * v - 1)  # → [-1, 1]

    # L2 normalize so cosine == dot
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def embed(text: str) -> list[float]:
    """Top-level embedding. Phase 1 == hash_embed.

    Phase 2 will dispatch by env var to a real provider. Keep callers using
    this function so the migration is one place.
    """
    return hash_embed(text)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity between two pre-normalized vectors."""
    if len(a) != len(b):
        raise ValueError(f"dim mismatch: {len(a)} vs {len(b)}")
    return sum(x * y for x, y in zip(a, b))
