import argparse
import sys
from collections.abc import Sequence

from backend.app.core.exceptions import NotFoundError
from backend.app.db.session import get_session_factory
from backend.app.repositories.user_repository import UserRepository
from backend.app.services.user_service import grant_admin_from_cli


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="WasherPlanner administration")
    commands = parser.add_subparsers(dest="command", required=True)
    grant_admin = commands.add_parser("grant-admin", help="Grant a registered user system administrator access")
    grant_admin.add_argument("user_id", type=int)
    args = parser.parse_args(argv)
    if not 0 < args.user_id <= 2**31 - 1:
        parser.error("user_id must be a positive 32-bit integer")

    try:
        with get_session_factory()() as db:
            grant_admin_from_cli(db, UserRepository(db), args.user_id)
    except NotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
