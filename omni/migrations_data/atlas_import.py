"""Atlas → Omni data import.

Consumes an Atlas v0.2 export bundle (created by `atlas export`) and
materializes it as a Workspace inside an existing Omni Org.

Bundle layout (from migration guide §3.1):

    atlas-export.tar.gz
    ├── manifest.json          # version + counts
    ├── files.jsonl            # one Atlas file record per line
    ├── tags.jsonl
    ├── decisions.jsonl
    ├── original/              # raw files, sha256-named (e.g. ab/abcd...pdf)
    └── llm_calls.jsonl        # optional

Imports are **idempotent**: running twice on the same bundle into the same
target Workspace deduplicates by (sha256, owner_id) and writes a single row.

Reverse path (rollback) is `omni admin export --format atlas-v0.2`.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import shutil
import tarfile
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from omni.db import SessionLocal
from omni.models.audit import AuditLog
from omni.models.file import File, Visibility
from omni.models.tenant import (
    Organization, Workspace, Team, User,
    OrgMembership, TeamMembership,
    OrgRole, WorkspaceRole, TeamRole,
)


log = logging.getLogger("omni.atlas_import")


# --------------------------------------------------------------------------- #
# Result + reporting
# --------------------------------------------------------------------------- #
@dataclasses.dataclass
class ImportReport:
    bundle_path: str
    target_org: str
    target_workspace: str
    files_seen: int = 0
    files_imported: int = 0
    files_skipped_dupe: int = 0
    files_skipped_missing_blob: int = 0
    decisions_imported: int = 0
    bytes_copied: int = 0
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    errors: list = dataclasses.field(default_factory=list)

    def summary(self) -> str:
        elapsed = (
            (self.finished_at - self.started_at).total_seconds()
            if self.started_at and self.finished_at else 0.0
        )
        return "\n".join([
            "─" * 56,
            f"  Atlas import — {self.bundle_path}",
            f"  Target:    {self.target_org} / {self.target_workspace}",
            f"  Files:     {self.files_imported} imported, "
            f"{self.files_skipped_dupe} dedup-skipped, "
            f"{self.files_skipped_missing_blob} missing-blob",
            f"  Decisions: {self.decisions_imported}",
            f"  Bytes:     {self.bytes_copied:,}",
            f"  Time:      {elapsed:.1f}s",
            f"  Errors:    {len(self.errors)}",
            "─" * 56,
        ])


# --------------------------------------------------------------------------- #
# Storage hook (Phase 1 stub: copy to ./var/storage/<sha256[:2]>/<sha256>)
# Phase 2 swaps this for omni.storage abstraction.
# --------------------------------------------------------------------------- #
def _put_blob(src_path: Path, sha256: str, root: Path) -> tuple[str, int]:
    """Copy src_path into the storage tree. Returns (storage_uri, bytes_copied)."""
    dest_dir = root / sha256[:2]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / sha256
    if dest.exists():
        return f"local://{dest}", 0
    shutil.copy2(src_path, dest)
    return f"local://{dest}", dest.stat().st_size


# --------------------------------------------------------------------------- #
# Bundle parsing
# --------------------------------------------------------------------------- #
def _open_bundle(path: str) -> Path:
    """Extract a tar.gz to a temp dir, or return path if already a directory."""
    p = Path(path)
    if p.is_dir():
        return p
    if not p.exists():
        raise FileNotFoundError(path)
    tmp = Path(tempfile.mkdtemp(prefix="omni-import-"))
    with tarfile.open(p, "r:gz") as tf:
        tf.extractall(tmp)
    return tmp


def _read_manifest(root: Path) -> dict:
    mp = root / "manifest.json"
    if not mp.exists():
        raise ValueError("manifest.json missing — not an Atlas v0.2 bundle?")
    m = json.loads(mp.read_text())
    if m.get("schema") not in ("atlas-v0.1", "atlas-v0.2"):
        log.warning("manifest schema=%r, attempting best-effort import", m.get("schema"))
    return m


def _iter_jsonl(root: Path, name: str) -> Iterable[dict]:
    p = root / name
    if not p.exists():
        return
    with p.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as e:
                log.warning("skip malformed line in %s: %s", name, e)


def _blob_path(root: Path, sha256: str) -> Optional[Path]:
    """Atlas convention: original/<first2>/<sha256>.<ext>"""
    sub = root / "original" / sha256[:2]
    if not sub.exists():
        return None
    for f in sub.iterdir():
        if f.name.startswith(sha256):
            return f
    return None


# --------------------------------------------------------------------------- #
# Resolution
# --------------------------------------------------------------------------- #
def _resolve_target(
    db: Session,
    *,
    org_slug: str,
    workspace_slug: str,
    owner_email: str,
    default_team_slug: str,
    create_missing: bool,
) -> tuple[Organization, Workspace, Team, User]:
    org = db.query(Organization).filter(Organization.slug == org_slug).one_or_none()
    if org is None:
        raise ValueError(f"Org not found: {org_slug}. Create it first via `omni admin org create`.")

    ws = (
        db.query(Workspace)
        .filter(Workspace.org_id == org.id, Workspace.slug == workspace_slug)
        .one_or_none()
    )
    if ws is None:
        if not create_missing:
            raise ValueError(f"Workspace {workspace_slug!r} not found in org {org_slug!r}")
        ws = Workspace(org_id=org.id, slug=workspace_slug, name=workspace_slug)
        db.add(ws); db.flush()
        log.info("created workspace %s in org %s", workspace_slug, org_slug)

    team = (
        db.query(Team)
        .filter(Team.workspace_id == ws.id, Team.slug == default_team_slug)
        .one_or_none()
    )
    if team is None:
        if not create_missing:
            raise ValueError(f"Team {default_team_slug!r} not found in workspace {workspace_slug!r}")
        team = Team(org_id=org.id, workspace_id=ws.id, slug=default_team_slug, name=default_team_slug)
        db.add(team); db.flush()
        log.info("created team %s in workspace %s", default_team_slug, workspace_slug)

    user = db.query(User).filter(User.email == owner_email).one_or_none()
    if user is None:
        if not create_missing:
            raise ValueError(f"Owner not found: {owner_email}")
        user = User(
            primary_org_id=org.id,
            email=owner_email,
            display_name=owner_email.split("@")[0],
            is_active=True,
        )
        db.add(user); db.flush()
        db.add(OrgMembership(org_id=org.id, user_id=user.id, role=OrgRole.MEMBER))
        db.add(TeamMembership(
            org_id=org.id, workspace_id=ws.id, team_id=team.id, user_id=user.id,
            role=TeamRole.MEMBER, ws_role=WorkspaceRole.MEMBER,
        ))
        log.info("created owner user %s", owner_email)

    return org, ws, team, user


# --------------------------------------------------------------------------- #
# The actual import
# --------------------------------------------------------------------------- #
def import_atlas_bundle(
    bundle_path: str,
    *,
    target_org: str,
    target_workspace: str,
    owner_email: str,
    default_visibility: str = "private",
    default_team: str = "imported",
    storage_root: str = "./var/storage",
    dry_run: bool = False,
    create_missing_workspace: bool = True,
    db: Optional[Session] = None,
) -> ImportReport:
    """Run the import. Returns a report.

    Idempotency: dedup is per (org_id, sha256, owner_id). Re-running on the
    same bundle creates 0 new file rows.
    """
    own_session = db is None
    db = db or SessionLocal()

    rep = ImportReport(
        bundle_path=bundle_path,
        target_org=target_org,
        target_workspace=target_workspace,
        started_at=datetime.utcnow(),
    )

    try:
        bundle_root = _open_bundle(bundle_path)
        manifest = _read_manifest(bundle_root)
        log.info("manifest: %s", {k: manifest.get(k) for k in ("schema", "exported_at", "file_count")})

        org, ws, team, owner = _resolve_target(
            db,
            org_slug=target_org,
            workspace_slug=target_workspace,
            owner_email=owner_email,
            default_team_slug=default_team,
            create_missing=create_missing_workspace,
        )

        try:
            vis = Visibility(default_visibility)
        except ValueError as e:
            raise ValueError(f"invalid default_visibility: {default_visibility!r}") from e

        storage = Path(storage_root)
        storage.mkdir(parents=True, exist_ok=True)

        # ---- files ----
        for row in _iter_jsonl(bundle_root, "files.jsonl"):
            rep.files_seen += 1
            try:
                sha = row["sha256"]
                filename = row.get("filename") or row.get("path") or sha
                size = int(row.get("size_bytes") or 0)
                mime = row.get("mime") or "application/octet-stream"
                title = row.get("title")
                summary = row.get("summary")
                tags = row.get("tags")
                entities = row.get("entities")
            except KeyError as e:
                rep.errors.append(f"files row missing key {e}: {row!r}")
                continue

            # dedup
            existing = (
                db.query(File)
                .filter(
                    File.org_id == org.id,
                    File.sha256 == sha,
                    File.owner_id == owner.id,
                )
                .one_or_none()
            )
            if existing is not None:
                rep.files_skipped_dupe += 1
                continue

            blob = _blob_path(bundle_root, sha)
            if blob is None:
                rep.files_skipped_missing_blob += 1
                rep.errors.append(f"missing blob: sha={sha[:12]} for {filename}")
                continue

            if dry_run:
                rep.files_imported += 1
                continue

            storage_uri, copied = _put_blob(blob, sha, storage)
            rep.bytes_copied += copied

            f = File(
                org_id=org.id,
                workspace_id=ws.id,
                team_id=team.id if vis == Visibility.TEAM else None,
                owner_id=owner.id,
                visibility=vis,
                filename=filename,
                mime=mime,
                size_bytes=size or (blob.stat().st_size if blob.exists() else 0),
                sha256=sha,
                storage_uri=storage_uri,
                title=title,
                summary=summary,
                tags=tags,
                entities=entities,
            )
            db.add(f)
            rep.files_imported += 1

        # ---- decisions → audit_log ----
        for row in _iter_jsonl(bundle_root, "decisions.jsonl"):
            try:
                action = row.get("action") or "atlas.decision"
                details = {**row, "_imported_from": "atlas-v0.2"}
            except Exception as e:  # pragma: no cover
                rep.errors.append(f"decisions row: {e}")
                continue

            if dry_run:
                rep.decisions_imported += 1
                continue

            db.add(AuditLog(
                org_id=org.id,
                workspace_id=ws.id,
                actor_id=owner.id,
                actor_email=owner.email,
                action=f"atlas.{action}",
                resource_type="atlas_decision",
                result="ok",
                details=details,
            ))
            rep.decisions_imported += 1

        # final summary audit row
        if not dry_run:
            db.add(AuditLog(
                org_id=org.id,
                workspace_id=ws.id,
                actor_id=owner.id,
                actor_email=owner.email,
                action="atlas.import.complete",
                resource_type="workspace",
                resource_id=ws.id,
                result="ok",
                details={
                    "bundle": os.path.basename(bundle_path),
                    "files_imported": rep.files_imported,
                    "files_skipped_dupe": rep.files_skipped_dupe,
                    "files_skipped_missing_blob": rep.files_skipped_missing_blob,
                    "decisions_imported": rep.decisions_imported,
                },
            ))

        if dry_run:
            db.rollback()
        else:
            db.commit()

    except Exception as e:
        rep.errors.append(f"FATAL: {type(e).__name__}: {e}")
        db.rollback()
        log.exception("import failed")
        raise
    finally:
        rep.finished_at = datetime.utcnow()
        if own_session:
            db.close()

    return rep
