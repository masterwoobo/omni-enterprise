"""Demo seed — populates a fresh Omni DB with realistic multi-tenant data.

Creates two orgs (Acme + Globex) so PoC demos and tests can verify
cross-tenant isolation immediately. Inside Acme, three workspaces
(Engineering, HR, Sales) with overlapping and non-overlapping users.

Run:
    python -m omni.seed_demo
    # or via CLI:
    python -m omni.cli seed-demo

Idempotent: re-running on an already-seeded DB is a no-op (deduped by slug/email).
"""
from __future__ import annotations

import dataclasses
import hashlib
import logging
import uuid
from typing import Optional

from sqlalchemy.orm import Session

from omni.db import SessionLocal
from omni.models.audit import AuditLog
from omni.models.file import File, FileACL, Visibility
from omni.models.tenant import (
    Organization, Workspace, Team, User,
    OrgMembership, TeamMembership,
    OrgRole, WorkspaceRole, TeamRole,
)


log = logging.getLogger("omni.seed_demo")


@dataclasses.dataclass
class SeedReport:
    orgs: int = 0
    workspaces: int = 0
    teams: int = 0
    users: int = 0
    org_memberships: int = 0
    team_memberships: int = 0
    files: int = 0
    acls: int = 0
    audit_rows: int = 0

    def summary(self) -> str:
        return "\n".join([
            "─" * 56,
            "  Demo seed complete",
            f"  Orgs:              {self.orgs}",
            f"  Workspaces:        {self.workspaces}",
            f"  Teams:             {self.teams}",
            f"  Users:             {self.users}",
            f"  Org memberships:   {self.org_memberships}",
            f"  Team memberships:  {self.team_memberships}",
            f"  Files:             {self.files}",
            f"  ACLs:              {self.acls}",
            f"  Audit rows:        {self.audit_rows}",
            "─" * 56,
        ])


# ----- helpers ----------------------------------------------------------- #

def _get_or_create_org(db: Session, slug: str, name: str) -> tuple[Organization, bool]:
    o = db.query(Organization).filter(Organization.slug == slug).one_or_none()
    if o:
        return o, False
    o = Organization(slug=slug, name=name)
    db.add(o); db.flush()
    return o, True


def _get_or_create_ws(db: Session, org: Organization, slug: str, name: str) -> tuple[Workspace, bool]:
    w = db.query(Workspace).filter(Workspace.org_id == org.id, Workspace.slug == slug).one_or_none()
    if w:
        return w, False
    w = Workspace(org_id=org.id, slug=slug, name=name)
    db.add(w); db.flush()
    return w, True


def _get_or_create_team(db: Session, ws: Workspace, slug: str, name: str) -> tuple[Team, bool]:
    t = db.query(Team).filter(Team.workspace_id == ws.id, Team.slug == slug).one_or_none()
    if t:
        return t, False
    t = Team(org_id=ws.org_id, workspace_id=ws.id, slug=slug, name=name)
    db.add(t); db.flush()
    return t, True


def _get_or_create_user(db: Session, org: Organization, email: str, display_name: str) -> tuple[User, bool]:
    u = db.query(User).filter(User.email == email).one_or_none()
    if u:
        return u, False
    u = User(primary_org_id=org.id, email=email, display_name=display_name, is_active=True)
    db.add(u); db.flush()
    return u, True


def _ensure_org_membership(db: Session, org: Organization, user: User, role: OrgRole) -> bool:
    m = db.query(OrgMembership).filter(
        OrgMembership.org_id == org.id, OrgMembership.user_id == user.id
    ).one_or_none()
    if m:
        return False
    db.add(OrgMembership(org_id=org.id, user_id=user.id, role=role))
    return True


def _ensure_team_membership(
    db: Session, team: Team, user: User,
    *, ws_role: WorkspaceRole = WorkspaceRole.MEMBER,
    team_role: TeamRole = TeamRole.MEMBER,
) -> bool:
    m = db.query(TeamMembership).filter(
        TeamMembership.team_id == team.id, TeamMembership.user_id == user.id
    ).one_or_none()
    if m:
        return False
    db.add(TeamMembership(
        org_id=team.org_id, workspace_id=team.workspace_id, team_id=team.id,
        user_id=user.id, role=team_role, ws_role=ws_role,
    ))
    return True


def _add_file(
    db: Session,
    *,
    org: Organization, ws: Workspace, owner: User,
    filename: str, body: str, visibility: Visibility,
    team: Optional[Team] = None, summary: Optional[str] = None,
    tags: Optional[list[str]] = None,
) -> Optional[File]:
    sha = hashlib.sha256(body.encode()).hexdigest()
    existing = db.query(File).filter(
        File.org_id == org.id, File.sha256 == sha, File.owner_id == owner.id
    ).one_or_none()
    if existing:
        return None
    f = File(
        org_id=org.id, workspace_id=ws.id,
        team_id=team.id if (team and visibility == Visibility.TEAM) else None,
        owner_id=owner.id, visibility=visibility,
        filename=filename, mime="text/plain",
        size_bytes=len(body), sha256=sha,
        storage_uri=f"local://demo/{sha}",
        title=filename, summary=summary, tags=tags or [],
    )
    db.add(f); db.flush()
    return f


# ----- the actual seed --------------------------------------------------- #

def seed_demo(db: Optional[Session] = None) -> SeedReport:
    own_session = db is None
    db = db or SessionLocal()
    rep = SeedReport()

    try:
        # ============ ACME (the customer) ============
        acme, c = _get_or_create_org(db, "acme", "Acme Inc.")
        rep.orgs += int(c)

        ws_eng, c = _get_or_create_ws(db, acme, "engineering", "Engineering")
        rep.workspaces += int(c)
        ws_hr, c = _get_or_create_ws(db, acme, "hr", "Human Resources")
        rep.workspaces += int(c)
        ws_sales, c = _get_or_create_ws(db, acme, "sales", "Sales")
        rep.workspaces += int(c)

        t_be, c = _get_or_create_team(db, ws_eng, "backend", "Backend")
        rep.teams += int(c)
        t_fe, c = _get_or_create_team(db, ws_eng, "frontend", "Frontend")
        rep.teams += int(c)
        t_hr_recr, c = _get_or_create_team(db, ws_hr, "recruiters", "Recruiters")
        rep.teams += int(c)
        t_sales_emea, c = _get_or_create_team(db, ws_sales, "emea", "EMEA")
        rep.teams += int(c)
        t_sales_amer, c = _get_or_create_team(db, ws_sales, "americas", "Americas")
        rep.teams += int(c)

        # users
        alice, c = _get_or_create_user(db, acme, "alice@acme.com", "Alice")
        rep.users += int(c)
        bob, c = _get_or_create_user(db, acme, "bob@acme.com", "Bob")
        rep.users += int(c)
        carol, c = _get_or_create_user(db, acme, "carol@acme.com", "Carol")
        rep.users += int(c)
        dan, c = _get_or_create_user(db, acme, "dan@acme.com", "Dan")
        rep.users += int(c)
        eve, c = _get_or_create_user(db, acme, "eve@acme.com", "Eve")
        rep.users += int(c)
        frank, c = _get_or_create_user(db, acme, "frank@acme.com", "Frank")
        rep.users += int(c)
        grace_admin, c = _get_or_create_user(db, acme, "grace@acme.com", "Grace (Admin)")
        rep.users += int(c)
        owner_henry, c = _get_or_create_user(db, acme, "henry@acme.com", "Henry (Owner)")
        rep.users += int(c)

        # org memberships
        for u, r in [
            (alice, OrgRole.MEMBER), (bob, OrgRole.MEMBER), (carol, OrgRole.MEMBER),
            (dan, OrgRole.MEMBER), (eve, OrgRole.MEMBER), (frank, OrgRole.MEMBER),
            (grace_admin, OrgRole.ADMIN), (owner_henry, OrgRole.OWNER),
        ]:
            rep.org_memberships += int(_ensure_org_membership(db, acme, u, r))

        # team memberships
        # Alice + Bob = Backend (Eng); Alice is Eng WS Admin
        rep.team_memberships += int(_ensure_team_membership(
            db, t_be, alice, ws_role=WorkspaceRole.ADMIN, team_role=TeamRole.ADMIN))
        rep.team_memberships += int(_ensure_team_membership(db, t_be, bob))

        # Carol = Frontend
        rep.team_memberships += int(_ensure_team_membership(db, t_fe, carol))

        # Dan = both Backend AND Sales-EMEA (multi-WS user)
        rep.team_memberships += int(_ensure_team_membership(db, t_be, dan))
        rep.team_memberships += int(_ensure_team_membership(db, t_sales_emea, dan))

        # Eve = HR / Recruiters
        rep.team_memberships += int(_ensure_team_membership(db, t_hr_recr, eve))

        # Frank = Sales / Americas
        rep.team_memberships += int(_ensure_team_membership(db, t_sales_amer, frank))

        # ===== files =====
        # private files (only owner sees)
        for u, fname in [
            (alice, "alice-personal-notes.md"),
            (bob, "bob-1on1-notes.md"),
            (eve, "eve-candidate-pipeline.md"),
            (frank, "frank-q1-pipeline.md"),
        ]:
            ws = ws_eng if u in (alice, bob) else (ws_hr if u == eve else ws_sales)
            f = _add_file(db, org=acme, ws=ws, owner=u, filename=fname,
                          body=f"private notes by {u.display_name}",
                          visibility=Visibility.PRIVATE,
                          summary=f"{u.display_name}'s private working file")
            if f: rep.files += 1

        # team-visible files
        for fname, owner, team, ws in [
            ("backend-architecture-rfc.md", alice, t_be, ws_eng),
            ("backend-runbook-prod.md", bob, t_be, ws_eng),
            ("frontend-design-system.md", carol, t_fe, ws_eng),
            ("hr-comp-bands-2026.md", eve, t_hr_recr, ws_hr),
            ("emea-q2-pipeline.md", dan, t_sales_emea, ws_sales),
            ("americas-pricing-deck.md", frank, t_sales_amer, ws_sales),
        ]:
            f = _add_file(db, org=acme, ws=ws, owner=owner, team=team,
                          filename=fname,
                          body=f"team document {fname}",
                          visibility=Visibility.TEAM,
                          summary=f"team-shared {fname}",
                          tags=[ws.slug, team.slug])
            if f: rep.files += 1

        # workspace-wide files
        for fname, owner, ws in [
            ("eng-onboarding.md", alice, ws_eng),
            ("eng-coding-standards.md", carol, ws_eng),
            ("hr-employee-handbook.md", eve, ws_hr),
            ("sales-icp-definition.md", frank, ws_sales),
        ]:
            f = _add_file(db, org=acme, ws=ws, owner=owner, filename=fname,
                          body=f"workspace-wide doc {fname}",
                          visibility=Visibility.WS,
                          summary=f"workspace-shared {fname}",
                          tags=[ws.slug, "shared"])
            if f: rep.files += 1

        # explicit ACL test: Bob's "comp question" private but ACL-shared with Eve (HR)
        f_acl = _add_file(db, org=acme, ws=ws_eng, owner=bob,
                          filename="bob-comp-question.md",
                          body="bob asking HR about comp",
                          visibility=Visibility.PRIVATE,
                          summary="bob × eve direct share via ACL")
        if f_acl:
            rep.files += 1
            db.add(FileACL(file_id=f_acl.id, user_id=eve.id,
                           permission="view", granted_by=bob.id))
            rep.acls += 1

        # ============ GLOBEX (a totally separate org for cross-tenant tests) ============
        globex, c = _get_or_create_org(db, "globex", "Globex Corporation")
        rep.orgs += int(c)
        ws_g_eng, c = _get_or_create_ws(db, globex, "engineering", "Engineering")
        rep.workspaces += int(c)
        t_g_be, c = _get_or_create_team(db, ws_g_eng, "core", "Core Team")
        rep.teams += int(c)

        zoe, c = _get_or_create_user(db, globex, "zoe@globex.com", "Zoe (Globex Owner)")
        rep.users += int(c)
        rep.org_memberships += int(_ensure_org_membership(db, globex, zoe, OrgRole.OWNER))
        rep.team_memberships += int(_ensure_team_membership(
            db, t_g_be, zoe, ws_role=WorkspaceRole.ADMIN, team_role=TeamRole.ADMIN))

        # globex has its own files. Acme users must NEVER see these.
        for fname in ["globex-secret-roadmap.md", "globex-q3-strategy.md"]:
            f = _add_file(db, org=globex, ws=ws_g_eng, owner=zoe, team=t_g_be,
                          filename=fname,
                          body=f"globex-internal {fname}",
                          visibility=Visibility.WS,  # max visible inside globex
                          summary="globex private — must not leak to acme")
            if f: rep.files += 1

        # ============ Audit row noting that demo seed ran ============
        db.add(AuditLog(
            org_id=acme.id, workspace_id=None,
            actor_id=owner_henry.id, actor_email=owner_henry.email,
            action="system.seed_demo", resource_type="org",
            resource_id=acme.id, result="ok",
            details={"summary": dataclasses.asdict(rep)},
        ))
        rep.audit_rows += 1

        db.commit()

    except Exception:
        db.rollback()
        log.exception("seed failed")
        raise
    finally:
        if own_session:
            db.close()

    return rep


if __name__ == "__main__":
    rep = seed_demo()
    print(rep.summary())
    print()
    print("  Demo accounts (mint a token via `omni mint-token --user-email <email>`):")
    print("    henry@acme.com    — Acme Owner")
    print("    grace@acme.com    — Acme Org Admin")
    print("    alice@acme.com    — Eng WS Admin (Backend)")
    print("    bob@acme.com      — Eng Member (Backend)")
    print("    carol@acme.com    — Eng Member (Frontend)")
    print("    dan@acme.com      — Multi-WS (Eng + Sales)")
    print("    eve@acme.com      — HR Recruiter")
    print("    frank@acme.com    — Sales Americas")
    print("    zoe@globex.com    — Globex Owner (cross-tenant test)")
