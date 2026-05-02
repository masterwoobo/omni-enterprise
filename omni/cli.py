"""Skeleton CLI: seed first org, mint dev JWT.

Usage:
    python -m omni.cli seed --org-name "Acme" --owner-email alice@acme.com
    python -m omni.cli mint-token --user-email alice@acme.com
"""
from __future__ import annotations

import argparse
import sys
import uuid
from datetime import datetime, timedelta, timezone

from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from omni.config import settings
from omni.db import SessionLocal
from omni.models.tenant import (
    Organization, Workspace, Team, User, OrgMembership, TeamMembership,
    OrgRole, WorkspaceRole, TeamRole,
)


def cmd_seed(args: argparse.Namespace) -> int:
    db: Session = SessionLocal()
    try:
        org = Organization(
            slug=_slugify(args.org_name),
            name=args.org_name,
            region="us-east-1",
            default_visibility="private",
        )
        db.add(org); db.flush()

        ws = Workspace(org_id=org.id, slug="general", name="General")
        db.add(ws); db.flush()

        team = Team(org_id=org.id, workspace_id=ws.id, slug="all", name="All Hands")
        db.add(team); db.flush()

        user = User(
            primary_org_id=org.id,
            email=args.owner_email,
            display_name=args.owner_email.split("@")[0],
            is_active=True,
        )
        db.add(user); db.flush()

        db.add(OrgMembership(org_id=org.id, user_id=user.id, role=OrgRole.OWNER))
        db.add(TeamMembership(
            org_id=org.id, workspace_id=ws.id, team_id=team.id, user_id=user.id,
            role=TeamRole.ADMIN, ws_role=WorkspaceRole.ADMIN,
        ))
        db.commit()

        print(f"Org:        {org.id}  ({org.slug})")
        print(f"Workspace:  {ws.id}   ({ws.slug})")
        print(f"Team:       {team.id} ({team.slug})")
        print(f"User:       {user.id} ({user.email})  role=OWNER")
        return 0
    except Exception as e:
        db.rollback()
        print(f"seed failed: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()


def cmd_seed_demo(args: argparse.Namespace) -> int:
    from omni.seed_demo import seed_demo
    rep = seed_demo()
    print(rep.summary())
    return 0


def cmd_import_atlas(args: argparse.Namespace) -> int:
    from omni.migrations_data.atlas_import import import_atlas_bundle
    rep = import_atlas_bundle(
        args.bundle,
        target_org=args.target_org,
        target_workspace=args.target_workspace,
        owner_email=args.owner,
        default_visibility=args.default_visibility,
        default_team=args.default_team,
        storage_root=args.storage_root,
        dry_run=args.dry_run,
    )
    print(rep.summary())
    if rep.errors:
        print("\nErrors:")
        for e in rep.errors[:20]:
            print("  -", e)
    return 0 if not rep.errors or args.dry_run else 1


def cmd_mint(args: argparse.Namespace) -> int:
    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.user_email).one_or_none()
        if user is None:
            print("user not found", file=sys.stderr)
            return 1
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": str(user.id),
                "org": str(user.primary_org_id),
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=settings.JWT_TTL_MINUTES)).timestamp()),
            },
            settings.JWT_SECRET,
            algorithm=settings.JWT_ALGORITHM,
        )
        print(token)
        return 0
    finally:
        db.close()


def _slugify(s: str) -> str:
    return "".join(c.lower() if c.isalnum() else "-" for c in s).strip("-") or str(uuid.uuid4())[:8]


def main() -> int:
    p = argparse.ArgumentParser(prog="omni")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Create a new Org with one Workspace, one Team, and a Owner user")
    p_seed.add_argument("--org-name", required=True)
    p_seed.add_argument("--owner-email", required=True)
    p_seed.set_defaults(fn=cmd_seed)

    p_mint = sub.add_parser("mint-token", help="Print a dev JWT for an existing user")
    p_mint.add_argument("--user-email", required=True)
    p_mint.set_defaults(fn=cmd_mint)

    p_demo = sub.add_parser("seed-demo", help="Populate demo data: 2 orgs (Acme + Globex), 9 users, 30+ files")
    p_demo.set_defaults(fn=cmd_seed_demo)

    p_imp = sub.add_parser("import-atlas", help="Import an Atlas v0.2 export bundle")
    p_imp.add_argument("bundle", help="Path to atlas-export.tar.gz or unpacked dir")
    p_imp.add_argument("--target-org", required=True, help="Target org slug")
    p_imp.add_argument("--target-workspace", required=True, help="Target workspace slug")
    p_imp.add_argument("--owner", required=True, help="Owner email (created if missing)")
    p_imp.add_argument("--default-visibility", default="private", choices=("private", "team", "ws"))
    p_imp.add_argument("--default-team", default="imported")
    p_imp.add_argument("--storage-root", default="./var/storage")
    p_imp.add_argument("--dry-run", action="store_true", help="Parse and validate, don't write")
    p_imp.set_defaults(fn=cmd_import_atlas)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
