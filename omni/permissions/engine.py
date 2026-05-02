"""The permission engine.

Two public APIs:

1.  `check(ctx, action, resource=None)` — gate a single mutation.
2.  `visible_files_filter(ctx, ws_id=None)` — return a SQLAlchemy expression
    that, when AND'd into a query on the `files` table, restricts results to
    what `ctx` is allowed to see.

(2) is the key abstraction. It makes "permission boundary" a first-class
ingredient of every read query, including the vector search added in Phase 2.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from sqlalchemy import and_, or_, exists, select
from sqlalchemy.sql.elements import ColumnElement

from omni.models.file import File, FileACL, Visibility
from omni.permissions.exceptions import PermissionDenied
from omni.permissions.roles import Action
from omni.tenancy.context import TenantContext


# ---------------------------------------------------------------------------
# 1. Single-action checks
# ---------------------------------------------------------------------------

def check(ctx: TenantContext, action: Action, resource: Optional[Any] = None) -> None:
    """Raise PermissionDenied if `ctx` cannot perform `action` on `resource`.

    `resource` is one of:
      - File instance              (for FILE_*)
      - Workspace id (UUID)        (for WS_*, TEAM_*)
      - None                       (for ORG_*, AUDIT_*)
    """
    a = action

    # ----- ORG-level
    if a in (Action.ORG_UPDATE_SETTINGS, Action.ORG_INVITE_MEMBER, Action.ORG_REMOVE_MEMBER, Action.WS_CREATE):
        if not ctx.is_org_admin():
            raise PermissionDenied(a.value, "org admin required")
        return
    if a in (Action.ORG_VIEW_BILLING, Action.ORG_TRANSFER):
        if not ctx.is_owner():
            raise PermissionDenied(a.value, "org owner required")
        return

    # ----- AUDIT
    if a in (Action.AUDIT_VIEW, Action.AUDIT_EXPORT):
        if not ctx.is_org_admin():
            raise PermissionDenied(a.value, "org admin required")
        return

    # ----- WS / TEAM
    if a in (Action.WS_UPDATE, Action.WS_DELETE, Action.TEAM_CREATE, Action.TEAM_UPDATE, Action.TEAM_DELETE,
             Action.TEAM_ADD_MEMBER, Action.TEAM_REMOVE_MEMBER):
        ws_id = _coerce_ws_id(resource)
        if ctx.is_org_admin():
            return
        if ctx.is_ws_admin(ws_id):
            return
        raise PermissionDenied(a.value, "workspace admin required")

    # ----- FILE
    if a == Action.FILE_VIEW:
        if not _can_view_file(ctx, resource):
            raise PermissionDenied(a.value, "no view permission on file")
        return
    if a == Action.FILE_DOWNLOAD:
        # download = view + audit (audit handled at call site)
        if not _can_view_file(ctx, resource):
            raise PermissionDenied(a.value, "no download permission on file")
        return
    if a == Action.FILE_UPLOAD:
        ws_id = _coerce_ws_id(resource)
        if not (ctx.can_see_workspace(ws_id) or ctx.is_org_admin()):
            raise PermissionDenied(a.value, "not a member of workspace")
        return
    if a == Action.FILE_EDIT:
        if not _can_edit_file(ctx, resource):
            raise PermissionDenied(a.value, "no edit permission on file")
        return
    if a == Action.FILE_DELETE:
        if not _can_delete_file(ctx, resource):
            raise PermissionDenied(a.value, "no delete permission on file")
        return
    if a == Action.FILE_SET_VISIBILITY:
        if not _can_edit_file(ctx, resource):
            raise PermissionDenied(a.value, "edit required to change visibility")
        return
    if a == Action.FILE_SET_VISIBILITY_WS:
        f: File = resource
        if not (ctx.is_org_admin() or ctx.is_ws_admin(f.workspace_id)):
            raise PermissionDenied(a.value, "ws admin required to set ws-wide visibility")
        return
    if a == Action.FILE_GRANT_ACL:
        if not _can_edit_file(ctx, resource):
            raise PermissionDenied(a.value, "edit required to grant ACL")
        return
    if a == Action.FILE_REINGEST:
        if not _can_edit_file(ctx, resource):
            raise PermissionDenied(a.value, "edit required to re-ingest")
        return

    # ----- PROPOSALS
    if a in (Action.PROPOSAL_CREATE, Action.PROPOSAL_VOTE, Action.PROPOSAL_APPLY):
        ws_id = _coerce_ws_id(resource)
        if ctx.can_see_workspace(ws_id) or ctx.is_org_admin():
            return
        raise PermissionDenied(a.value, "workspace member required")

    if a == Action.API_KEY_MANAGE:
        if not ctx.is_org_admin():
            raise PermissionDenied(a.value, "org admin required")
        return

    # Default deny
    raise PermissionDenied(a.value, "unknown action")


# ---------------------------------------------------------------------------
# 2. Visibility filter — the centerpiece
# ---------------------------------------------------------------------------

def visible_files_filter(
    ctx: TenantContext,
    workspace_id: Optional[uuid.UUID] = None,
) -> ColumnElement:
    """Return an SQLAlchemy boolean expression to AND into queries on `File`.

    A file is visible to ctx iff ALL of:
      - file.org_id == ctx.org_id                      (mandatory tenant scope)
      - file.deleted_at IS NULL                         (skeleton: soft-delete filter)
      - one of:
          * org admin (then any ws scope works)
          * file.owner_id == ctx.user_id
          * (visibility=ws) AND file.workspace_id ∈ ctx.workspaces
          * (visibility=team) AND file.team_id ∈ ctx.teams
          * exists FileACL row for ctx.user_id on file.id

    If `workspace_id` is given, also AND `file.workspace_id == workspace_id`.

    Org admin gets unfiltered access within their org. **Never across orgs.**
    """
    base = and_(
        File.org_id == ctx.org_id,
        File.deleted_at.is_(None),
    )
    if workspace_id is not None:
        base = and_(base, File.workspace_id == workspace_id)

    if ctx.is_org_admin():
        return base

    visible = []

    # 1. owner
    visible.append(File.owner_id == ctx.user_id)

    # 2. visibility=ws within user's workspaces
    ws_ids = list(ctx.all_workspace_ids())
    if ws_ids:
        visible.append(
            and_(
                File.visibility == Visibility.WS,
                File.workspace_id.in_(ws_ids),
            )
        )

    # 3. visibility=team within user's teams
    team_ids = list(ctx.all_team_ids())
    if team_ids:
        visible.append(
            and_(
                File.visibility == Visibility.TEAM,
                File.team_id.in_(team_ids),
            )
        )

    # 4. explicit ACL
    acl_subq = (
        select(FileACL.id)
        .where(FileACL.file_id == File.id, FileACL.user_id == ctx.user_id)
        .correlate(File)
        .exists()
    )
    visible.append(acl_subq)

    return and_(base, or_(*visible))


# ---------------------------------------------------------------------------
# 3. Convenience predicates (used by `check` and by code that has the file in hand)
# ---------------------------------------------------------------------------

def _coerce_ws_id(resource: Any) -> uuid.UUID:
    if isinstance(resource, uuid.UUID):
        return resource
    if hasattr(resource, "workspace_id"):
        return resource.workspace_id
    if hasattr(resource, "id"):
        return resource.id
    raise PermissionDenied("workspace_id", "could not resolve workspace from resource")


def _can_view_file(ctx: TenantContext, f: File) -> bool:
    return can_view_file(ctx, f)


def _can_edit_file(ctx: TenantContext, f: File) -> bool:
    return can_edit_file(ctx, f)


def _can_delete_file(ctx: TenantContext, f: File) -> bool:
    if f.org_id != ctx.org_id:
        return False
    if ctx.is_org_admin():
        return True
    if f.owner_id == ctx.user_id:
        return True
    return ctx.is_ws_admin(f.workspace_id)


def can_view_file(ctx: TenantContext, f: File) -> bool:
    if f is None or f.org_id != ctx.org_id or f.deleted_at is not None:
        return False
    if ctx.is_org_admin():
        return True
    if f.owner_id == ctx.user_id:
        return True
    if f.visibility == Visibility.WS and f.workspace_id in ctx.all_workspace_ids():
        return True
    if f.visibility == Visibility.TEAM and f.team_id and f.team_id in ctx.all_team_ids():
        return True
    # ACL — caller may have it eager-loaded; otherwise route uses the SQL filter.
    if any(a.user_id == ctx.user_id for a in (f.acls or [])):
        return True
    return False


def can_edit_file(ctx: TenantContext, f: File) -> bool:
    if f is None or f.org_id != ctx.org_id or f.deleted_at is not None:
        return False
    if ctx.is_org_admin():
        return True
    if f.owner_id == ctx.user_id:
        return True
    if ctx.is_ws_admin(f.workspace_id):
        return True
    # ACL with permission >= edit
    for a in (f.acls or []):
        if a.user_id == ctx.user_id and a.permission == "edit":
            return True
    return False


def can_set_visibility(ctx: TenantContext, f: File, target: Visibility) -> bool:
    if not can_edit_file(ctx, f):
        return False
    if target == Visibility.WS:
        return ctx.is_org_admin() or ctx.is_ws_admin(f.workspace_id)
    return True
