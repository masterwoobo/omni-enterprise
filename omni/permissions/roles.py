"""Action enum and role capability matrix.

Each Action is a permission verb. The matrix declares which (OrgRole / WSRole)
combinations are required.
"""
from __future__ import annotations

import enum


class Action(str, enum.Enum):
    # File actions
    FILE_VIEW = "file.view"
    FILE_DOWNLOAD = "file.download"
    FILE_UPLOAD = "file.upload"
    FILE_EDIT = "file.edit"
    FILE_DELETE = "file.delete"
    FILE_SET_VISIBILITY = "file.set_visibility"   # to PRIVATE/TEAM
    FILE_SET_VISIBILITY_WS = "file.set_visibility_ws"  # to WS (more sensitive)
    FILE_REINGEST = "file.reingest"
    FILE_GRANT_ACL = "file.grant_acl"

    # Tenancy actions
    ORG_UPDATE_SETTINGS = "org.update_settings"
    ORG_INVITE_MEMBER = "org.invite_member"
    ORG_REMOVE_MEMBER = "org.remove_member"
    ORG_VIEW_BILLING = "org.view_billing"
    ORG_TRANSFER = "org.transfer"

    WS_CREATE = "workspace.create"
    WS_UPDATE = "workspace.update"
    WS_DELETE = "workspace.delete"

    TEAM_CREATE = "team.create"
    TEAM_UPDATE = "team.update"
    TEAM_DELETE = "team.delete"
    TEAM_ADD_MEMBER = "team.add_member"
    TEAM_REMOVE_MEMBER = "team.remove_member"

    # Proposals
    PROPOSAL_CREATE = "proposal.create"
    PROPOSAL_VOTE = "proposal.vote"
    PROPOSAL_APPLY = "proposal.apply"

    # Audit / Governance
    AUDIT_VIEW = "audit.view"
    AUDIT_EXPORT = "audit.export"

    # Service
    API_KEY_MANAGE = "api_key.manage"
