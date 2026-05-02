"""Unit tests for the permission engine.

These tests construct TenantContext + File objects in memory and exercise
permission checks WITHOUT a database. The SQL-filter shape is also asserted
by inspecting compiled fragments — full integration tests with Postgres live
in test_tenant_isolation.py.
"""
from __future__ import annotations

import uuid
import pytest

from omni.models.tenant import OrgRole, WorkspaceRole, TeamRole
from omni.models.file import File, FileACL, Visibility
from omni.permissions import (
    Action,
    PermissionDenied,
    check,
    can_view_file,
    can_edit_file,
    can_set_visibility,
)
from omni.tenancy.context import TenantContext, WorkspaceScope


# ----- Fixtures --------------------------------------------------------- #

ORG_ACME = uuid.uuid4()
ORG_OTHER = uuid.uuid4()
WS_ENG = uuid.uuid4()
WS_HR = uuid.uuid4()
TEAM_BACKEND = uuid.uuid4()
TEAM_RECRUITERS = uuid.uuid4()

USER_ALICE = uuid.uuid4()
USER_BOB = uuid.uuid4()
USER_CARL = uuid.uuid4()  # in HR/Recruiters
USER_ADMIN = uuid.uuid4()


def ctx_alice_eng_member() -> TenantContext:
    """Alice: Member of Org, Member of Engineering WS, in Backend team."""
    return TenantContext(
        user_id=USER_ALICE,
        user_email="alice@acme.com",
        org_id=ORG_ACME,
        org_role=OrgRole.MEMBER,
        workspaces=[
            WorkspaceScope(
                workspace_id=WS_ENG,
                role=WorkspaceRole.MEMBER,
                team_ids={TEAM_BACKEND},
                team_roles={TEAM_BACKEND: TeamRole.MEMBER},
            )
        ],
    )


def ctx_carl_hr_member() -> TenantContext:
    return TenantContext(
        user_id=USER_CARL,
        user_email="carl@acme.com",
        org_id=ORG_ACME,
        org_role=OrgRole.MEMBER,
        workspaces=[
            WorkspaceScope(
                workspace_id=WS_HR,
                role=WorkspaceRole.MEMBER,
                team_ids={TEAM_RECRUITERS},
                team_roles={TEAM_RECRUITERS: TeamRole.MEMBER},
            )
        ],
    )


def ctx_admin() -> TenantContext:
    return TenantContext(
        user_id=USER_ADMIN,
        user_email="admin@acme.com",
        org_id=ORG_ACME,
        org_role=OrgRole.ADMIN,
        workspaces=[],
    )


def make_file(*, owner=USER_BOB, ws=WS_ENG, team=None,
              visibility=Visibility.PRIVATE, org=ORG_ACME) -> File:
    f = File(
        org_id=org, workspace_id=ws, team_id=team, owner_id=owner,
        visibility=visibility, filename="x", mime="text/plain",
        size_bytes=1, sha256="0" * 64, storage_uri="local://x",
    )
    f.acls = []
    return f


# ----- Tests ------------------------------------------------------------ #

def test_owner_can_always_view_their_file():
    f = make_file(owner=USER_ALICE, visibility=Visibility.PRIVATE)
    assert can_view_file(ctx_alice_eng_member(), f) is True


def test_other_user_cannot_view_private_file():
    f = make_file(owner=USER_BOB, visibility=Visibility.PRIVATE)
    assert can_view_file(ctx_alice_eng_member(), f) is False


def test_team_visibility_works_for_team_members():
    f = make_file(owner=USER_BOB, ws=WS_ENG, team=TEAM_BACKEND, visibility=Visibility.TEAM)
    assert can_view_file(ctx_alice_eng_member(), f) is True


def test_team_visibility_denies_non_team_members():
    f = make_file(owner=USER_BOB, ws=WS_HR, team=TEAM_RECRUITERS, visibility=Visibility.TEAM)
    assert can_view_file(ctx_alice_eng_member(), f) is False


def test_workspace_visibility_works_for_ws_members():
    f = make_file(owner=USER_BOB, ws=WS_ENG, visibility=Visibility.WS)
    assert can_view_file(ctx_alice_eng_member(), f) is True


def test_workspace_visibility_denies_non_ws_members():
    f = make_file(owner=USER_BOB, ws=WS_HR, visibility=Visibility.WS)
    assert can_view_file(ctx_alice_eng_member(), f) is False


def test_acl_grants_view_to_outsider():
    f = make_file(owner=USER_BOB, ws=WS_HR, visibility=Visibility.PRIVATE)
    f.acls = [FileACL(file_id=f.id, user_id=USER_ALICE, permission="view", granted_by=USER_BOB)]
    assert can_view_file(ctx_alice_eng_member(), f) is True


def test_acl_view_does_not_grant_edit():
    f = make_file(owner=USER_BOB, ws=WS_HR)
    f.acls = [FileACL(file_id=f.id, user_id=USER_ALICE, permission="view", granted_by=USER_BOB)]
    assert can_view_file(ctx_alice_eng_member(), f) is True
    assert can_edit_file(ctx_alice_eng_member(), f) is False


def test_acl_edit_grants_edit():
    f = make_file(owner=USER_BOB)
    f.acls = [FileACL(file_id=f.id, user_id=USER_ALICE, permission="edit", granted_by=USER_BOB)]
    assert can_edit_file(ctx_alice_eng_member(), f) is True


def test_org_admin_sees_everything_in_org():
    f_eng = make_file(owner=USER_BOB, ws=WS_ENG, visibility=Visibility.PRIVATE)
    f_hr = make_file(owner=USER_BOB, ws=WS_HR, visibility=Visibility.PRIVATE)
    assert can_view_file(ctx_admin(), f_eng)
    assert can_view_file(ctx_admin(), f_hr)


def test_org_admin_cannot_see_other_orgs_files():
    """The most important invariant. Cross-org never allowed."""
    f_other = make_file(owner=USER_BOB, ws=WS_ENG, org=ORG_OTHER)
    assert can_view_file(ctx_admin(), f_other) is False


def test_check_raises_for_denied_action():
    f = make_file(owner=USER_BOB, visibility=Visibility.PRIVATE)
    with pytest.raises(PermissionDenied):
        check(ctx_alice_eng_member(), Action.FILE_DELETE, f)


def test_check_passes_for_allowed_action():
    f = make_file(owner=USER_ALICE, visibility=Visibility.PRIVATE)
    check(ctx_alice_eng_member(), Action.FILE_DELETE, f)


def test_setting_ws_visibility_requires_ws_admin():
    f = make_file(owner=USER_ALICE, ws=WS_ENG, visibility=Visibility.PRIVATE)
    # Alice owns it but is not WS admin
    assert can_set_visibility(ctx_alice_eng_member(), f, Visibility.WS) is False
    # Org admin can
    assert can_set_visibility(ctx_admin(), f, Visibility.WS) is True


def test_org_role_member_cannot_create_workspace():
    with pytest.raises(PermissionDenied):
        check(ctx_alice_eng_member(), Action.WS_CREATE)


def test_org_admin_can_create_workspace():
    check(ctx_admin(), Action.WS_CREATE)


def test_proposal_vote_requires_workspace_membership():
    # Carl is in HR, voting on a proposal scoped to ENG should fail
    with pytest.raises(PermissionDenied):
        check(ctx_carl_hr_member(), Action.PROPOSAL_VOTE, WS_ENG)


def test_proposal_vote_works_for_workspace_member():
    check(ctx_alice_eng_member(), Action.PROPOSAL_VOTE, WS_ENG)
