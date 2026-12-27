"""A fresh, disposable PostgreSQL schema for each catalog replacement test."""

import unittest
from contextlib import nullcontext
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from lib.db import Base, engine, utc_now
from lib.migrate import migrate
from lib.models import FeedState, Listing, ListingAlias, Match, Resume, User
from lib.sync import _rebuild_in_transaction, rebuild_jobs


class RebuildTest(unittest.TestCase):
    def setUp(self):
        connection = engine.connect()
        self.addCleanup(connection.close)
        tx = connection.begin()
        self.addCleanup(tx.rollback)
        schema = "refresh_test_" + uuid4().hex
        connection.execute(text(f"CREATE SCHEMA {schema}"))
        connection.execute(text(f"SET LOCAL search_path TO {schema}"))
        Base.metadata.create_all(connection, checkfirst=False)
        self.db = Session(connection, join_transaction_mode="create_savepoint")
        self.addCleanup(self.db.close)
        user = User(
            email="test@example.com",
            password_hash="unused",
            onboarded=True,
            preferences={"roles": ["Python developer"]},
        )
        self.db.add(user)
        self.db.flush()
        self.user_id = user.id
        self.db.add(
            Resume(
                user_id=user.id,
                label="Test",
                text="Python developer Django with 2 years of experience",
            )
        )
        for status in ("New", "Saved", "Applied", "Dismissed"):
            listing = Listing(
                url=f"https://example.org/{status}",
                title="Python developer",
                company="Old",
            )
            self.db.add(listing)
            self.db.flush()
            self.db.add(ListingAlias(job_id=listing.id, url=listing.url, source="Old"))
            self.db.add(
                Match(
                    user_id=user.id,
                    job_id=listing.id,
                    status=status,
                    score=9,
                    notes="Private note" if status == "Saved" else "",
                    analysis={"screened_revision": 0},
                )
            )
        lease = utc_now() + timedelta(seconds=40)
        self.db.add(FeedState(source="Example", lease_until=lease))
        self.db.flush()
        base = {
            "source": "Example",
            "title": "Python developer",
            "company": "Example",
            "remote": False,
            "location": "",
            "salary": "",
            "url": "https://example.org/strong",
            "snippet": "Python Django. 2 years of experience",
        }
        jobs = [
            base,
            {
                **base,
                "url": "https://example.org/senior",
                "snippet": "Python Django. 8 years of experience",
            },
            {
                **base,
                "url": "https://example.org/weak",
                "snippet": "Go Rust React Kubernetes GraphQL TypeScript",
            },
        ]
        self.batches = {"Example": (lease, jobs, None)}

    def test_repair_missing_active_on_version_four(self):
        connection = self.db.connection()
        connection.execute(
            text("CREATE TABLE ramlal_migrations (version INTEGER PRIMARY KEY)")
        )
        connection.execute(text("INSERT INTO ramlal_migrations VALUES (4)"))
        connection.execute(text("ALTER TABLE listings DROP COLUMN active"))
        with patch("lib.migrate.engine") as test_engine:
            test_engine.begin.return_value = nullcontext(connection)
            migrate()
            self.assertEqual(
                connection.scalar(text("SELECT count(*) FROM listings WHERE active")), 4
            )
            connection.execute(text("UPDATE listings SET active=false"))
            migrate()
            self.assertEqual(
                connection.scalar(text("SELECT count(*) FROM listings WHERE active")), 0
            )
        self.assertEqual(_rebuild_in_transaction(self.db, self.batches), (3, 1, 1))

    def test_only_qualified_matches_and_private_history_survive(self):
        self.assertEqual(_rebuild_in_transaction(self.db, self.batches), (3, 1, 1))
        items = self.db.execute(
            select(Match, Listing).join(Listing, Listing.id == Match.job_id)
        ).all()
        by_status = {m.status: (m, j) for m, j in items}
        self.assertEqual(len(items), 4)
        self.assertIsNone(self.db.get(ListingAlias, "https://example.org/New"))
        match, listing = by_status["New"]
        self.assertTrue(listing.active)
        self.assertTrue(listing.url.endswith("/strong"))
        self.assertGreater(match.score, 7)
        self.assertEqual(by_status["Saved"][0].notes, "Private note")
        for status in ("Saved", "Dismissed", "Applied"):
            self.assertFalse(by_status[status][1].active)
            self.assertNotIn("screened_revision", by_status[status][0].analysis)

    def test_failed_scoring_rolls_back_deletions_and_feed_updates(self):
        with (
            self.assertRaisesRegex(RuntimeError, "scoring failed"),
            self.db.begin_nested(),
            patch(
                "lib.sync.recommendation", side_effect=RuntimeError("scoring failed")
            ),
        ):
            _rebuild_in_transaction(self.db, self.batches)
        self.assertEqual(len(self.db.scalars(select(Match)).all()), 4)
        self.assertIsNotNone(self.db.get(ListingAlias, "https://example.org/New"))
        self.assertIsNone(self.db.get(FeedState, "Example").refreshed_at)

    @patch("lib.migrate.migrate")
    @patch("lib.sync.refresh_catalog", return_value=0)
    @patch("lib.sync._rebuild_in_transaction")
    def test_no_fresh_sources_never_replaces_jobs(self, swap, refresh, migrate):
        with self.assertRaisesRegex(RuntimeError, "Existing jobs kept"):
            rebuild_jobs()
        swap.assert_not_called()
