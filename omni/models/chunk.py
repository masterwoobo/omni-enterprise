"""FileChunk — the unit of vector search.

A File is split into chunks at ingest time; each chunk carries its own
embedding plus a denormalized copy of the (org_id, workspace_id, team_id,
visibility) so that vector search can WHERE-filter without joining.

The denormalization is deliberate:
  - Vector indexes (ivfflat / HNSW) only support equality filters on
    side-channel columns. Multi-table joins inside an ANN query are slow.
  - The owning File's permission attributes are immutable from the chunk's
    perspective: when a File's visibility changes, all its chunks need a
    cascading UPDATE. We do this in a single transaction in
    `permissions.cascade_visibility_to_chunks(file_id)`.

This file is part of the Phase 2 M3 milestone (Vector Search). It compiles
under the same SQLAlchemy stub regime so it can be exercised by tests today
without pgvector installed.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    String,
    Integer,
    DateTime,
    ForeignKey,
    Enum,
    Index,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from omni.db import Base
from omni.models.file import Visibility


class FileChunk(Base):
    """One chunk of a File with its embedding and denormalized scope.

    Indexes:
      - (org_id) — first-class tenant filter
      - (workspace_id, visibility) — for ws/team scope filtering
      - (file_id, position) — for chunk reassembly
      - HNSW/ivfflat on embedding (Phase 2 production migration)

    Phase 1 skeleton uses `JSONB` for embedding so this module can be imported
    without pgvector. Phase 2 migration alters the column to `vector(N)`.
    """
    __tablename__ = "file_chunks"
    __table_args__ = (
        Index("ix_chunk_org", "org_id"),
        Index("ix_chunk_ws_vis", "workspace_id", "visibility"),
        Index("ix_chunk_file_pos", "file_id", "position"),
        Index("ix_chunk_team", "team_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id", ondelete="CASCADE"), nullable=False
    )

    # Denormalized from `files` for ANN-friendly WHERE
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    team_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    visibility: Mapped[Visibility] = mapped_column(
        Enum(Visibility, name="file_visibility"), nullable=False
    )

    # Position in the parent file (0-indexed)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # The text and its semantic vector
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Phase 1: embedding stored as JSONB list[float]; Phase 2 → vector(N)
    embedding: Mapped[list] = mapped_column(JSONB, nullable=False)

    # Optional metadata (page number, slide index, audio timestamp range, …)
    chunk_meta: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
