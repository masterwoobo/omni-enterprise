"""Ingest pipeline.

File → chunks → embed → FileChunk records.

Phase 1: text-only sliding-window chunker, used by tests + dev. Phase 2 ports
the 18+ format extractors from Atlas (PDF/DOCX/PPTX/XLSX/audio/video/…).

Public surface:
    chunk_text(text, ...)          → list[Chunk]
    ingest_text_into_file(...)     → list[FileChunk] (full pipeline)
"""
from omni.ingest.chunker import chunk_text, ChunkSpec
from omni.ingest.pipeline import ingest_text_into_file, IngestResult

__all__ = [
    "chunk_text",
    "ChunkSpec",
    "ingest_text_into_file",
    "IngestResult",
]
