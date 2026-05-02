"""TenantContext — the resolved scope of a single request.

Created once at the start of each request by `get_tenant_context()` and
flows down to every layer. Nothing in the system should issue a query
without one of these in hand.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import List, Set

from omni.models.tenant import OrgRole, WorkspaceRole, TeamRole


@dataclass
class WorkspaceScope:
    workspace_id: uuid.UUID
    role: WorkspaceRole
    team_ids: Set[uuid.UUID] = field(default_factory=set)
    team_roles: dict = field(default_factory=dict)  # team_id -> TeamRole


@dataclass
class TenantContext:
    """Pinned tenant scope for one request.

    Every API handler receives one of these. Permission checks and
    queries derive their boundary from this context.
    """
    user_id: uuid.UUID
    user_email: str
    org_id: uuid.UUID
    org_role: OrgRole

    # All workspaces the user has access to within this org, with their
    # workspace-level role and the teams they belong to.
    workspaces: List[WorkspaceScope] = field(default_factory=list)

    # Optional: if the request targets a specific workspace, this is set.
    # Routes that touch workspace-scoped resources should call
    # `assert_workspace(ws_id)` to pin it.
    active_workspace_id: uuid.UUID | None = None

    # Request metadata for audit
    ip: str | None = None
    user_agent: str | None = None

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def is_org_admin(self) -> bool:
        return self.org_role in (OrgRole.OWNER, OrgRole.ADMIN)

    def is_owner(self) -> bool:
        return self.org_role == OrgRole.OWNER

    def is_guest(self) -> bool:
        return self.org_role == OrgRole.GUEST

    def workspace(self, ws_id: uuid.UUID) -> WorkspaceScope | None:
        for ws in self.workspaces:
            if ws.workspace_id == ws_id:
                return ws
        return None

    def is_ws_admin(self, ws_id: uuid.UUID) -> bool:
        ws = self.workspace(ws_id)
        return ws is not None and ws.role == WorkspaceRole.ADMIN

    def can_see_workspace(self, ws_id: uuid.UUID) -> bool:
        return self.workspace(ws_id) is not None

    def is_in_team(self, team_id: uuid.UUID) -> bool:
        for ws in self.workspaces:
            if team_id in ws.team_ids:
                return True
        return False

    def all_team_ids(self) -> Set[uuid.UUID]:
        out: Set[uuid.UUID] = set()
        for ws in self.workspaces:
            out |= ws.team_ids
        return out

    def all_workspace_ids(self) -> Set[uuid.UUID]:
        return {ws.workspace_id for ws in self.workspaces}
