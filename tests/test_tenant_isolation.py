"""Integration test: with two orgs in the same DB, queries with one Org's
TenantContext must NEVER return rows from the other Org's tables.

This test requires Postgres + the migration applied. It is skipped by default;
set RUN_DB_TESTS=1 to run it.
"""
from __future__ import annotations

import os
import uuid
import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"),
    reason="set RUN_DB_TESTS=1 to run integration tests",
)


def test_cross_org_isolation_for_files(db_session):
    """Both orgs upload files. Each org's queries must only see their own."""
    from omni.models.tenant import Organization, Workspace, Team, User, OrgMembership, TeamMembership, OrgRole, WorkspaceRole, TeamRole
    from omni.models.file import File, Visibility
    from omni.permissions import visible_files_filter
    from omni.tenancy.context import TenantContext, WorkspaceScope

    db = db_session

    # Two completely separate orgs
    def setup_org(slug: str, email: str):
        org = Organization(slug=slug, name=slug.upper())
        db.add(org); db.flush()
        ws = Workspace(org_id=org.id, slug="general", name="General")
        db.add(ws); db.flush()
        team = Team(org_id=org.id, workspace_id=ws.id, slug="all", name="All")
        db.add(team); db.flush()
        user = User(primary_org_id=org.id, email=email, display_name=email.split("@")[0])
        db.add(user); db.flush()
        db.add(OrgMembership(org_id=org.id, user_id=user.id, role=OrgRole.OWNER))
        db.add(TeamMembership(org_id=org.id, workspace_id=ws.id, team_id=team.id, user_id=user.id,
                              role=TeamRole.ADMIN, ws_role=WorkspaceRole.ADMIN))
        return org, ws, team, user

    org_a, ws_a, team_a, alice = setup_org("acme", "alice@acme.com")
    org_b, ws_b, team_b, bob = setup_org("globex", "bob@globex.com")

    # 5 files in each org (visibility WS so they'd be max-visible)
    for i in range(5):
        db.add(File(
            org_id=org_a.id, workspace_id=ws_a.id, owner_id=alice.id, team_id=team_a.id,
            visibility=Visibility.WS, filename=f"a-{i}.txt", mime="text/plain",
            size_bytes=1, sha256="a" * 64, storage_uri=f"local://a-{i}",
        ))
        db.add(File(
            org_id=org_b.id, workspace_id=ws_b.id, owner_id=bob.id, team_id=team_b.id,
            visibility=Visibility.WS, filename=f"b-{i}.txt", mime="text/plain",
            size_bytes=1, sha256="b" * 64, storage_uri=f"local://b-{i}",
        ))
    db.commit()

    # Alice's context (owner of acme)
    ctx_alice = TenantContext(
        user_id=alice.id, user_email=alice.email,
        org_id=org_a.id, org_role=OrgRole.OWNER,
        workspaces=[WorkspaceScope(workspace_id=ws_a.id, role=WorkspaceRole.ADMIN, team_ids={team_a.id})],
    )

    rows = db.query(File).filter(visible_files_filter(ctx_alice)).all()

    assert len(rows) == 5
    assert all(r.org_id == org_a.id for r in rows)
    assert not any(r.filename.startswith("b-") for r in rows)


def test_admin_cannot_see_other_org_files(db_session):
    """Even an org admin cannot see another org's files."""
    from omni.models.tenant import Organization, OrgRole, WorkspaceRole
    from omni.models.file import File, Visibility
    from omni.permissions import visible_files_filter
    from omni.tenancy.context import TenantContext, WorkspaceScope

    db = db_session

    org_a = Organization(slug="acme2", name="Acme2")
    org_b = Organization(slug="globex2", name="Globex2")
    db.add_all([org_a, org_b]); db.flush()

    # File in org_b
    db.add(File(
        org_id=org_b.id,
        workspace_id=uuid.uuid4(),  # arbitrary; permission filter only cares about org
        owner_id=uuid.uuid4(),
        visibility=Visibility.WS,
        filename="secret.txt",
        mime="text/plain",
        size_bytes=1,
        sha256="c" * 64,
        storage_uri="local://secret",
    ))
    db.commit()

    # Build a context for org_a as admin
    fake_admin_ctx = TenantContext(
        user_id=uuid.uuid4(),
        user_email="admin@acme2.com",
        org_id=org_a.id,
        org_role=OrgRole.ADMIN,
        workspaces=[],
    )

    rows = db.query(File).filter(visible_files_filter(fake_admin_ctx)).all()
    assert len(rows) == 0


@pytest.fixture
def db_session():
    """Session with a clean transaction that rolls back at the end."""
    from omni.db import SessionLocal, engine, Base
    Base.metadata.create_all(engine)
    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()
