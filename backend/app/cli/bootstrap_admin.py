"""Secure CLI for provisioning an initial ADMIN account without predictable defaults."""

import argparse
from getpass import getpass
import os
import sys

from app.db.session import create_db_engine, create_session_factory, require_database_url
from app.services.auth_service import bootstrap_admin_user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Provision an ADMIN user via explicit flags, ADMIN_BOOTSTRAP_* environment "
            "variables, or interactive password prompt."
        )
    )
    parser.add_argument(
        "--email",
        default=os.environ.get("ADMIN_BOOTSTRAP_EMAIL"),
        help="Admin email address (or set ADMIN_BOOTSTRAP_EMAIL).",
    )
    parser.add_argument(
        "--full-name",
        default=os.environ.get("ADMIN_BOOTSTRAP_NAME"),
        help="Admin display name (or set ADMIN_BOOTSTRAP_NAME).",
    )
    parser.add_argument(
        "--allow-additional-admin",
        action="store_true",
        help="Allow creating another ADMIN account when one already exists.",
    )
    args = parser.parse_args(argv)

    email = (args.email or "").strip() or input("Admin email: ").strip()
    full_name = (args.full_name or "").strip() or input("Admin full name: ").strip()

    password = os.environ.get("ADMIN_BOOTSTRAP_PASSWORD")
    if password is None:
        password = getpass("Admin password (min 12 chars): ")
        confirm = getpass("Confirm admin password: ")
        if password != confirm:
            print("Bootstrap failed: passwords did not match.", file=sys.stderr)
            return 1

    engine = create_db_engine(require_database_url())
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as db:
            admin = bootstrap_admin_user(
                db,
                email=email,
                full_name=full_name,
                password=password,
                allow_additional_admin=args.allow_additional_admin,
            )
            print(
                f"Provisioned ADMIN user_id={admin.user_id} email={admin.email} "
                f"is_active={admin.is_active}"
            )
            return 0
    except Exception as exc:
        print(f"Bootstrap failed: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
