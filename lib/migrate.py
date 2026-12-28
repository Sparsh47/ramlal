"""Transactional, reversible migrations for the multi-user workspace."""

import argparse

from sqlalchemy import inspect, text

from lib.db import Base, engine
from lib.models import (
    Delivery,
    FeedState,
    Listing,
    ListingAlias,
    Login,
    Match,
    Resume,
    SyncRun,
    User,
)

WORKSPACE_V1 = [
    Base.metadata.tables[model.__tablename__]
    for model in (User, Login, Resume, Listing, Match, SyncRun)
]


def migrate(direction: str = "up") -> None:
    """Install or revert the workspace while preserving both legacy tables."""
    if direction not in {"up", "down", "down-one"}:
        raise ValueError("Expected up, down-one or down")
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('ramlal:schema'))"))
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS ramlal_migrations (version INTEGER PRIMARY KEY)"
            )
        )
        version = conn.scalar(
            text("SELECT coalesce(max(version), 0) FROM ramlal_migrations")
        )
        if version > 5:
            raise RuntimeError("The database uses a newer workspace schema")
        if direction == "up" and version == 0:
            # Refuse to take ownership of unrelated preexisting tables.
            Base.metadata.create_all(bind=conn, tables=WORKSPACE_V1, checkfirst=False)
            conn.execute(text("INSERT INTO ramlal_migrations (version) VALUES (1)"))
        # Install before the v3 alias backfill, which reads all Listing columns.
        # A deployment may already record v4 without the column. Inspect the
        # live table so healthy startups avoid an exclusive ALTER TABLE lock.
        if direction == "up" and not any(
            column["name"] == "active"
            for column in inspect(conn).get_columns("listings")
        ):
            conn.execute(
                text(
                    "ALTER TABLE listings ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT true"
                )
            )
        if direction == "up" and version < 2:
            Base.metadata.tables[FeedState.__tablename__].create(bind=conn)
            conn.execute(text("INSERT INTO ramlal_migrations (version) VALUES (2)"))
        if direction == "up" and version < 3:
            from lib.dedup import backfill_aliases

            Base.metadata.tables[ListingAlias.__tablename__].create(bind=conn)
            backfill_aliases(conn)
            conn.execute(text("INSERT INTO ramlal_migrations (version) VALUES (3)"))
        if direction == "up" and version < 4:
            conn.execute(text("INSERT INTO ramlal_migrations (version) VALUES (4)"))
        if direction == "up" and version < 5:
            Delivery.__table__.create(bind=conn, checkfirst=True)
            # Historical first-delivery dates are unknown. Do not credit them today.
            conn.execute(
                text("""
                INSERT INTO deliveries (user_id, job_id, url)
                SELECT m.user_id, m.job_id, l.url FROM matches m
                JOIN listings l ON m.job_id = l.id
                ON CONFLICT DO NOTHING
            """)
            )
            conn.execute(text("INSERT INTO ramlal_migrations (version) VALUES (5)"))
        if direction != "up":
            target = max(version - 1, 0) if direction == "down-one" else 0
            if target < 5 <= version:
                Delivery.__table__.drop(bind=conn)
            if target < 4 <= version:
                conn.execute(text("ALTER TABLE listings DROP COLUMN active"))
            if target < 3 <= version:
                Base.metadata.tables[ListingAlias.__tablename__].drop(bind=conn)
            if target < 2 <= version:
                Base.metadata.tables[FeedState.__tablename__].drop(bind=conn)
            if target < 1 <= version:
                Base.metadata.drop_all(bind=conn, tables=WORKSPACE_V1)
            if target:
                conn.execute(
                    text("DELETE FROM ramlal_migrations WHERE version > :target"),
                    {"target": target},
                )
            else:
                conn.execute(text("DROP TABLE ramlal_migrations"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("up", help="Create the workspace schema")
    commands.add_parser(
        "down-one", help="Revert only the most recent workspace migration"
    )
    commands.add_parser(
        "down", help="Remove the workspace tables and all multi-user data"
    )
    legacy = commands.add_parser(
        "import-legacy", help="Import the original candidate into an existing account"
    )
    legacy.add_argument(
        "email", help="Email address of the original candidate's account"
    )
    args = parser.parse_args()
    if args.command == "import-legacy":
        from lib.import_legacy import import_legacy

        migrate()
        import_legacy(args.email)
    else:
        migrate(args.command)


if __name__ == "__main__":
    main()
