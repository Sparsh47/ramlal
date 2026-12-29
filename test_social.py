"""Isolated PostgreSQL tests for the handoff from the original cron to the inbox."""

import unittest
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

import main
from lib import sync
from lib.db import Base, Job, engine, utc_now
from lib.models import Delivery, Listing, Match, Resume, SyncRun, User
from lib.social import public_listings

LINKEDIN = {
    "url": "https://in.linkedin.com/jobs/view/react-engineer-123?trk=test",
    "title": "Acme is hiring React.js Engineer in Bengaluru | LinkedIn",
    "snippet": "React TypeScript. 2 years of experience.",
}
WELLFOUND = {
    "url": "https://www.wellfound.com/jobs/456-founding-engineer?utm_medium=test",
    "title": "Founding Engineer at Example • Remote | Wellfound",
    "snippet": "Python Django. 2 years of experience.",
}


class SearchTest(unittest.TestCase):
    def test_public_fields_only(self):
        jobs = public_listings(
            [
                dict(
                    LINKEDIN,
                    score=10,
                    reasons="personal",
                    applied=True,
                    auto_apply_ready=True,
                ),
                dict(LINKEDIN, url="https://www.linkedin.com/jobs/view/123"),
                WELLFOUND,
                dict(LINKEDIN, url="https://www.linkedin.com/jobs/search"),
                dict(LINKEDIN, url="https://www.linkedin.com.invalid/jobs/view/999"),
                dict(
                    LINKEDIN,
                    url="https://www.linkedin.com/jobs/view/321",
                    snippet="Pay $20 to apply.",
                ),
                dict(
                    WELLFOUND,
                    url="https://wellfound.com/jobs/1-other",
                    requiresPayment=True,
                ),
                dict(
                    WELLFOUND,
                    url="https://wellfound.com/jobs/2-expired",
                    snippet="No longer accepting applications",
                ),
                dict(WELLFOUND, url="https://wellfound.com/company/123"),
                dict(WELLFOUND, url="https://wellfound.com/jobs/3-other", title=""),
            ]
        )
        linkedin, wellfound = jobs
        self.assertEqual(linkedin["url"], "https://www.linkedin.com/jobs/view/123")
        self.assertEqual(linkedin["title"], "React.js Engineer")
        self.assertEqual(linkedin["company"], "Acme")
        self.assertEqual(linkedin["location"], "Bengaluru")
        self.assertEqual(wellfound["company"], "Example")
        self.assertEqual(wellfound["source"], "Wellfound")
        self.assertTrue(wellfound["remote"])
        self.assertFalse(linkedin["auto_apply_ready"])
        self.assertFalse({"score", "reasons", "applied"} & linkedin.keys())


class SocialSyncTest(unittest.TestCase):
    def setUp(self):
        conn = engine.connect()
        self.addCleanup(conn.close)
        tx = conn.begin()
        self.addCleanup(tx.rollback)
        schema = "social_test_" + uuid4().hex
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET LOCAL search_path TO {schema}"))
        Base.metadata.create_all(conn, checkfirst=False)
        self.sessions = sessionmaker(
            bind=conn, join_transaction_mode="create_savepoint"
        )
        self.enterContext(patch("lib.sync.SessionLocal", self.sessions))
        self.enterContext(patch("lib.migrate.migrate"))
        self.enterContext(
            patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError("Unexpected network call"),
            )
        )
        with self.sessions.begin() as db:
            for i, role in enumerate(["Frontend Developer", "Software Engineer"], 1):
                db.add(
                    User(
                        id=i,
                        email=f"test{i}@example.com",
                        password_hash="unused",
                        onboarded=True,
                        preferences={"roles": [role]},
                    )
                )
                db.flush()
                db.add(
                    Resume(
                        user_id=i,
                        text=(
                            "Frontend Developer React TypeScript with 3 years of experience"
                            if i == 1
                            else "Software Engineer Python Django with 3 years of experience"
                        ),
                    )
                )

    def test_existing_cron_reuses_unscored_hits_and_rescreens_locally(self):
        fee = dict(LINKEDIN, url="https://www.linkedin.com/jobs/view/234")
        with (
            patch("main.log"),
            patch("main.check_env"),
            patch("main.parse_resume", return_value={}),
            patch("main.build_search_queries", return_value=["developer"]),
            patch("main.get_existing_urls_db", return_value=set()),
            patch(
                "main.search_jobs", return_value=[LINKEDIN, WELLFOUND, fee]
            ) as search,
            patch(
                "main.score_all_jobs",
                return_value=[dict(fee, score=8), dict(LINKEDIN, score=4)],
            ) as old_score,
            patch(
                "main.fetch_job_details",
                return_value={
                    "fetch_success": True,
                    "content": "Payment required to apply.",
                },
            ),
            patch("main.score_job") as rescore,
            patch("lib.sync.refresh_catalog") as refresh,
        ):
            main.run()
            search.assert_called_once_with("developer", num_results=5)
            old_score.assert_called_once()
            rescore.assert_not_called()
            with self.sessions() as db:
                ids = db.scalars(select(SyncRun.id)).all()
            self.assertEqual(len(ids), 2)
            for run_id in ids:
                sync._execute(run_id, fetch=True)
            refresh.assert_not_called()
        with self.sessions() as db:
            self.assertEqual(len(db.scalars(select(Listing)).all()), 2)
            results = db.execute(
                select(Match, Listing).join(Listing).order_by(Match.user_id)
            ).all()
            self.assertEqual(
                [(m.user_id, job.source) for m, job in results],
                [(1, "LinkedIn"), (2, "Wellfound")],
            )
            self.assertTrue(all(m.score > 7 for m, _ in results))
            for run in db.scalars(select(SyncRun)):
                self.assertEqual(run.status, "completed")
                self.assertEqual(run.results["new_count"], 1)
                self.assertEqual(
                    sum(v["qualified"] for v in run.results["social"].values()), 1
                )

    def test_backfill_deduplicates_and_keeps_private_history_out(self):
        now = utc_now()
        with self.sessions.begin() as db:
            db.add_all(
                [
                    Job(
                        **LINKEDIN,
                        score=1,
                        reasons="private notes",
                        status="Applied",
                        applied=True,
                        date_found=now,
                    ),
                    Job(**WELLFOUND, score=10, date_found=now - timedelta(days=31)),
                    Job(
                        **dict(
                            WELLFOUND,
                            url="https://wellfound.com/jobs/789",
                            snippet="Python Django, 8 years required",
                        ),
                        score=10,
                    ),
                ]
            )
        for i in range(2):
            stats = {}
            sync.score_account(1, 0, lambda *_: None, fetch=False, stats=stats)
            self.assertEqual(stats["new_count"], 1 - i)
            self.assertEqual(stats["social"]["LinkedIn"]["qualified"], 1)
            self.assertEqual(stats["social"]["Wellfound"]["checked"], 1)
        with self.sessions() as db:
            job = db.scalar(select(Listing).filter_by(source="LinkedIn"))
            self.assertEqual(job.date_found, now)
            self.assertEqual(job.last_seen_at, now)
            self.assertEqual(len(db.scalars(select(Delivery)).all()), 1)
            match = db.scalars(select(Match)).one()
            self.assertEqual(match.status, "New")
            self.assertNotIn("private", match.reasons)
            self.assertGreater(match.score, 7)

    def test_later_summary_does_not_erase_explicit_requirements(self):
        sync.publish_search_results(
            [
                dict(
                    LINKEDIN,
                    snippet="React TypeScript. Minimum 6 years of experience required.",
                )
            ]
        )
        sync.publish_search_results([LINKEDIN])
        stats = {}
        sync.score_account(1, 0, lambda *_: None, fetch=False, stats=stats)
        self.assertEqual(stats["excluded"]["experience"], 1)
        self.assertEqual(stats["new_count"], 0)
