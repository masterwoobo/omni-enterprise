"""File model with multi-tenant scoping and visibility."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Optional, List

from sqlalchemy import (
    String,
    Integer,
    DateTime,
    ForeignKey,
    Enum,
    UniqueConstraint,
    Index,
    Text,
    BigInteger,
    func,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from omni.db import Base


class Visibility(str, enum.Enum):
    """File visibility within a Workspace.

    PRIVATE — only owner + explicit ACL entries can see.
    TEAM    — owner + everyone in `team_id` can see.
    WS      — everyone in the Workspace can see (only WS Admin can set this).
    """
    PRIVATE = "private"
    TEAM = "team"
    WS = "ws"


class File(Base):
    __tablename__ = "files"
    __table_args__ = (
        Index("ix_file_org", "org_id"),
        Index("ix_file_ws", "workspace_id"),
        Index("ix_file_team", "team_id"),
        Index("ix_file_owner", "owner_id"),
        Index("ix_file_visibility", "workspace_id", "visibility"),
        Index("ix_file_sha256", "org_id", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    team_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    visibility: Mapped[Visibility] = mapped_column(
        Enum(Visibility, name="file_visibility"),
        nullable=False,
        default=Visibility.PRIVATE,
    )

    # File content metadata
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(1024), nullable=False)

    # Knowledge metadata (filled in by Phase 2 ingest)
    title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)
    entities: Mapped[Optional[list]] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    acls: Mapped[List["FileACL"]] = relationship(back_populates="file", cascade="all, delete-orphan")
    versions: Mapped[List["FileVersion"]] = relationship(back_populates="file", cascade="all, delete-orphan")


class FileACL(Base):
    """Per-user explicit grant on a file (additive on top of visibility).

    A row here grants `permission` to `user_id` on `file_id`, regardless of
    workspace/team membership. Used for "share with one person" cases.
    """
    __tablename__ = "file_acls"
    __table_args__ = (
        UniqueConstraint("file_id", "user_id", name="uq_file_acl"),
        Index("ix_file_acl_user", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("files.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    permission: Mapped[str] = mapped_column(String(16), nullable=False, default="view")  # view | comment | edit
    granted_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    file: Mapped["File"] = relationship(back_populates="acls")


class FileVersion(Base):
    """Immutable historical version of a file (re-ingest creates new version)."""
    __tablename__ = "file_versions"
    __table_args__ = (
        UniqueConstraint("file_id", "version", name="uq_file_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("files.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    file: Mapped["File"] = relationship(back_populates="versions")
