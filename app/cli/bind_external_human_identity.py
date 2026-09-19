"""Bind an exact OIDC issuer and subject to an existing local user."""

import argparse
from uuid import UUID

from app.services.external_identity_binding import bind_external_human_identity


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=UUID, required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--subject", required=True)
    args = parser.parse_args()

    from app.core.config import get_settings
    from app.db.session import SessionLocal

    try:
        with SessionLocal.begin() as db:
            result = bind_external_human_identity(
                db,
                get_settings(),
                user_id=args.user_id,
                issuer=args.issuer,
                subject=args.subject,
            )
    except Exception:
        # Do not echo the subject, connection details, or raw database errors.
        parser.exit(1, "Binding failed; no identity change was committed.\n")

    if result.created:
        print("External human identity binding created.")
    else:
        print("External human identity binding already exists; no change made.")


if __name__ == "__main__":
    main()
