"""Operator commands.

    python -m app.cli sync-permissions     # run on every deploy (the container entrypoint does)
    python -m app.cli create-admin         # first administrator; prompts for the password
    python -m app.cli export-openapi --out ../frontend/openapi.json

There are no default or built-in credentials. The first admin must be created here.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.db import get_engine
from app.modules.identity import passwords
from app.modules.identity.bootstrap import sync_permissions_and_roles
from app.modules.identity.models import Role, User
from app.modules.identity.permissions import Role as RoleCode
from app.modules.pipeline.stages import sync_stages
from app.modules.taxonomy.service import sync_reference_data


def _sync(db: DbSession) -> int:
    result = sync_permissions_and_roles(db)
    print(f"Permissions synced: {result}")
    return 0


def _create_admin(db: DbSession, email: str, full_name: str, *, password_stdin: bool = False) -> int:
    settings = get_settings()
    email = email.strip().lower()
    try:  # the same check as the sign-in form, so the account can actually sign in
        TypeAdapter(EmailStr).validate_python(email)
    except ValidationError:
        print(f"'{email}' is not an address the sign-in page accepts (for example .local is refused). "
              "Use a real-looking address such as name@company.com.", file=sys.stderr)
        return 1
    if db.scalar(select(User.id).where(User.email == email)):
        print("A user with that email already exists.", file=sys.stderr)
        return 1
    sync_permissions_and_roles(db)
    while True:
        if password_stdin:  # scripted installs: the password arrives on standard input, never as an argument
            pw = sys.stdin.readline().rstrip("\n")
            result = passwords.check_password_policy(
                pw, min_length=settings.password_min_length, email=email, full_name=full_name)
            if not result.ok:
                print("\n".join(result.problems), file=sys.stderr)
                return 1
            break
        pw = getpass.getpass("Password (hidden): ")
        if pw != getpass.getpass("Repeat password: "):
            print("Passwords do not match.")
            continue
        result = passwords.check_password_policy(
            pw, min_length=settings.password_min_length, email=email, full_name=full_name
        )
        if result.ok:
            break
        print("\n".join(result.problems))
    admin_role = db.scalar(select(Role).where(Role.code == RoleCode.ADMIN.value))
    user = User(email=email, full_name=full_name.strip(), password_hash=passwords.hash_password(pw),
                password_changed_at=utcnow(), roles=[admin_role] if admin_role else [])
    db.add(user)
    db.flush()
    audit.record(db, "user.created_by_cli", actor_id=None, entity_type="user", entity_id=user.id,
                 after={"email": email, "roles": ["admin"]})
    db.commit()
    print(f"Administrator {email} created. Two-factor setup is required at first sign-in.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sync-permissions", help="sync permission catalogue and system roles")
    sub.add_parser("sync-reference-data", help="add missing VLSI domains and skills (never removes any)")
    p = sub.add_parser("create-admin", help="create an administrator account")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    o = sub.add_parser("export-openapi", help="write the OpenAPI schema (for frontend type generation)")
    o.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    if args.command == "export-openapi":  # needs no database
        from app.main import create_app

        Path(args.out).write_text(json.dumps(create_app().openapi(), indent=2), encoding="utf-8")
        print(f"OpenAPI schema written to {args.out}")
        return 0

    with DbSession(get_engine()) as db:
        if args.command == "sync-permissions":
            return _sync(db)
        if args.command == "sync-reference-data":
            print(f"Reference data synced (added): {sync_reference_data(db)}")
            print(f"Pipeline stages added: {sync_stages(db)}")
            return 0
        return _create_admin(db, args.email, args.name, password_stdin=args.password_stdin)


if __name__ == "__main__":
    raise SystemExit(main())
