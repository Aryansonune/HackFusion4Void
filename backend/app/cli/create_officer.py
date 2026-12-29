"""Create (or report) a local officer account in the SQLite dev database.

Usage (from backend/):
    GRS_DB_MODE=sqlite python -m app.cli.create_officer \
        --email electrical.sensitive@local.test --name "Electrical Sensitive Officer" \
        --department D005 --level duty --sensitive

A random password is generated and printed once when --password is not given.
Refuses non-SQLite databases. Existing emails are only changed with --reset-password (password only).
"""

from __future__ import annotations

import argparse
import secrets
import sys
import uuid

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import create_db_engine, create_session_factory, require_database_url
from app.models import OfficerRoutingProfile, User, UserRole


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--department", required=True, help="e.g. D005 (Electricity)")
    p.add_argument("--level", choices=["duty", "supervisor", "senior"], default="duty")
    p.add_argument("--sensitive", action="store_true", help="clear for sensitive cases")
    p.add_argument("--password", default=None)
    p.add_argument(
        "--reset-password",
        action="store_true",
        help="set a new password for an existing account (signs out its old sessions)",
    )
    args = p.parse_args()

    url = require_database_url()
    if not url.startswith("sqlite:///"):
        print("REFUSED: only runs against sqlite:/// databases.", file=sys.stderr)
        return 1
    password = args.password or ("Off-" + secrets.token_urlsafe(9) + "!7")
    engine = create_db_engine(url)
    try:
        with create_session_factory(engine)() as db:
            existing = db.scalar(select(User).where(User.email == args.email))
            if existing is not None:
                if not args.reset_password:
                    print(f"EXISTS: {args.email} (nothing changed; add --reset-password to set a new one)")
                    return 0
                existing.password_hash = hash_password(password)
                existing.token_version = (existing.token_version or 1) + 1
                db.commit()
                print(f"PASSWORD RESET for {args.email}")
                if not args.password:
                    print(f"PASSWORD: {password}")
                return 0
            user = User(
                user_id=str(uuid.uuid4()),
                email=args.email,
                full_name=args.name,
                password_hash=hash_password(password),
                role=UserRole.OFFICER.value,
                department_id=args.department,
                can_handle_sensitive=args.sensitive,
                officer_level=args.level,
                is_active=True,
                token_version=1,
            )
            db.add(user)
            db.flush()
            db.add(
                OfficerRoutingProfile(
                    user_id=user.user_id,
                    is_available=True,
                    jurisdiction_area="Nanded",
                    skills_json=[],
                    is_designated_duty_officer=False,
                )
            )
            db.commit()
        print(f"CREATED {args.email} dept={args.department} level={args.level} sensitive={args.sensitive}")
        if not args.password:
            print(f"PASSWORD: {password}")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
