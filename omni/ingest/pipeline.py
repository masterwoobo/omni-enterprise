"""Ingest pipeline orchestrator.

Takes a File record + its raw text → splits → embeds → produces FileChunk
records that inherit the file's tenant/permission scope.

The single most important property of this module:

    Every emitted FileChunk has org_id, workspace_id, team_id, owner_id,
    visibility EXACTLY equal to the parent File. There is no path that
    sets these from any other source.

This is why the search-fuzz test holds: the chunks can NEVER drift from
their parent's permission scope, because we copy and never edit.

Idempotency: re-running ingest on a File deletes its existing chunks first,
then writes the new set in a single transaction. This is intentional —
re-ingest after a content change should produce a fresh chunk set, not
merge with stale ones.
"""
from __future__ import annotations

import dataclasses
import logging
import uuid
from typing import Iterable, List, Optional

from omni.ingest.chunker import chunk_text, ChunkSpec
from omni.search.embed import embed
from omni.models.chunk import FileChunk
from omni.models.file import File


log = logging.getLogger("omni.ingest.pipeline")


@dataclasses.dataclass
class IngestResult:
    file_id: uuid.UUID
    chunks_emitted: int
    bytes_processed: int
    text_chars: int
    avg_chunk_chars: float
    chunks: List[FileChunk] = dataclasses.field(default_factory=list)


def ingest_text_into_file(
    file: "File",
    text: str,
    *,
    max_chars: int = 1500,
    overlap_chars: int = 200,
    embed_fn=embed,
) -> IngestResult:
    """Pure function: takes the parent File + its text, returns FileChunk records.

    Caller is responsible for:
      - Deleting old chunks if re-ingesting (the orchestrator does this)
      - Calling the SQLAlchemy session to add() and commit() the returned chunks

    Why not call the session inside? Because tests want to exercise the chunk
    construction without a DB; the session lives in the route handler.
    """
    if file is None:
        raise ValueError("file is required")
    if not isinstance(text, str):
        raise TypeError("text must be str")

    chunks = chunk_text(text, max_chars=max_chars, overlap_chars=overlap_chars)
    out: List[FileChunk] = []
    for spec in chunks:
        emb = embed_fn(spec.text)
        out.append(_build_chunk(file, spec, emb))

    total = sum(len(c.text) for c in out)
    return IngestResult(
        file_id=file.id,
        chunks_emitted=len(out),
        bytes_processed=len(text.encode("utf-8")),
        text_chars=len(text),
        avg_chunk_chars=(total / len(out)) if out else 0.0,
        chunks=out,
    )


def _build_chunk(file: "File", spec: ChunkSpec, embedding) -> FileChunk:
    """Construct a FileChunk inheriting parent's permission scope.

    NEVER set any of (org_id, workspace_id, team_id, owner_id, visibility)
    from input parameters. They MUST come from the parent File. This
    function is the single chokepoint where this rule is enforced.
    """
    return FileChunk(
        id=uuid.uuid4(),
        file_id=file.id,
        # ↓ INHERITED from parent — DO NOT OVERRIDE in any caller
        org_id=file.org_id,
        workspace_id=file.workspace_id,
        team_id=file.team_id,
        owner_id=file.owner_id,
        visibility=file.visibility,
        # ↑ INHERITED end
        position=spec.position,
        text=spec.text,
        embedding=embedding,
        chunk_meta={"start": spec.start, "end": spec.end},
    )
