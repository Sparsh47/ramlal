"""Isolated PostgreSQL regression checks for account boundaries and scoring."""

import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

from api.main import app
from lib.db import SessionLocal
from lib.models import Listing, Match, User


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.identifier = uuid4().hex
        self.a, self.b = TestClient(app), TestClient(app)
        self.emails = [f"{self.identifier}-{i}@example.com" for i in range(2)]
        self.addCleanup(self.cleanup_data)
        for email, client in zip(self.emails, [self.a, self.b]):
            response = client.post(
                "/api/auth/register", json={"email": email, "password": uuid4().hex}
            )
            self.assertEqual(response.status_code, 201)
        with SessionLocal.begin() as db:
            listing = Listing(
                title="Python developer",
                company="Test",
                snippet="Python Django",
                url=f"https://example.org/{self.identifier}",
            )
            db.add(listing)
            db.flush()
            self.job_id = listing.id

    def cleanup_data(self):
        with SessionLocal.begin() as db:
            db.execute(delete(User).where(User.email.in_(self.emails)))
            db.execute(
                delete(Listing).where(
                    Listing.url == f"https://example.org/{self.identifier}"
                )
            )

    def job(self, client):
        return next(
            item for item in client.get("/api/jobs").json() if item["id"] == self.job_id
        )

    @patch("lib.sync.refresh_catalog", return_value=1)
    def test_fee_gated_history(self, _refresh):
        user_id = self.a.get("/api/me").json()["id"]
        with SessionLocal.begin() as db:
            db.get(Listing, self.job_id).source = "Remote OK"
        self.a.post("/api/resume", data={"label": "Dev", "text": "Python developer"})
        self.assertTrue(
            self.a.put("/api/preferences", json={"roles": ["Developer"]}).json()[
                "onboarded"
            ]
        )
        with SessionLocal.begin() as db:
            self.assertIsNone(db.get(Match, (user_id, self.job_id)))
            # Existing unreviewed matches predate the filter.
            db.add(Match(user_id=user_id, job_id=self.job_id))
        self.assertNotIn(
            self.job_id, [job["id"] for job in self.a.get("/api/jobs").json()]
        )
        for stage in ("Saved", "Applied"):
            with SessionLocal.begin() as db:
                db.get(Match, (user_id, self.job_id)).status = stage
            self.assertEqual(self.job(self.a)["status"], stage)

    @patch("lib.sync.refresh_catalog", return_value=1)
    def test_screening_changes_keep_tracked_jobs(self, _refresh):
        uploaded = self.a.post(
            "/api/resume",
            data={
                "label": "Python",
                "text": "Python Developer Django\nWork Experience\nAcme Jan 2022 - Dec 2023\nQA Apr 2022 - Jan 2023",
            },
        )
        resume = uploaded.json()["user"]["resumes"][0]
        self.assertEqual(resume["experience_months"], 24)
        self.assertNotIn("text", resume)
        self.a.put("/api/preferences", json={"roles": ["Developer"]})
        self.assertEqual(self.job(self.a)["analysis"]["resume_months"], 24)

        def update_requirement(years):
            with SessionLocal.begin() as db:
                db.get(
                    Listing, self.job_id
                ).snippet = f"Python Django. {years} years of experience"
            self.a.post("/api/sync").raise_for_status()

        update_requirement(4)
        self.assertNotIn(self.job_id, [j["id"] for j in self.a.get("/api/jobs").json()])
        update_requirement(2)
        self.assertEqual(self.job(self.a)["analysis"]["required_months"], 24)
        self.a.patch(
            f"/api/jobs/{self.job_id}", json={"status": "Saved", "notes": "Keep me"}
        ).raise_for_status()
        update_requirement(5)
        saved = self.job(self.a)
        self.assertEqual(saved["status"], "Saved")
        self.assertEqual(saved["notes"], "Keep me")
        self.assertNotIn("screened_revision", saved["analysis"])
        self.assertFalse(saved["recommended"])

    @patch("lib.sync.refresh_catalog", return_value=1)
    def test_first_time_matches_and_open_trigger(self, refresh):
        self.a.post(
            "/api/resume",
            data={"text": "Python developer Django with 2 years of experience"},
        )
        self.a.put(
            "/api/preferences", json={"roles": ["Python developer"]}
        ).raise_for_status()
        self.assertIsNotNone(self.job(self.a)["delivered_at"])

        def sync():
            run = self.a.post("/api/sync?trigger=open").json()["job_id"]
            result = self.a.get(f"/api/resume/status/{run}").json()
            self.assertEqual(result["trigger"], "open")
            self.assertFalse(refresh.call_args.kwargs["force"])
            self.assertEqual(result["daily_target"], 20)
            self.assertEqual(
                result["checked"],
                result["updated_count"] + sum(result["excluded"].values()),
            )
            return result

        baseline = sync()
        self.assertEqual(baseline["new_count"], 0)
        self.assertGreaterEqual(baseline["last_24h"], 1)
        with SessionLocal.begin() as db:
            db.get(
                Listing, self.job_id
            ).snippet = "Python Django. 6 years of experience"
        self.assertGreaterEqual(sync()["excluded"]["experience"], 1)
        with SessionLocal.begin() as db:
            self.assertIsNone(
                db.get(Match, (self.a.get("/api/me").json()["id"], self.job_id))
            )
            db.get(Listing, self.job_id).snippet = "Python Django"
        restored = sync()
        self.assertEqual(restored["new_count"], 0)
        self.assertEqual(restored["last_24h"], baseline["last_24h"])

    @patch("lib.sync.refresh_catalog", return_value=1)
    def test_strict_score_boundary(self, _refresh):
        user_id = self.a.get("/api/me").json()["id"]
        uploaded = self.a.post(
            "/api/resume", data={"label": "Dev", "text": "Python developer Django"}
        )
        resume_id = uploaded.json()["user"]["resumes"][0]["id"]

        def match(score):
            return {
                "resume_id": resume_id,
                "score": score,
                "reasons": "Test",
                "analysis": {},
            }

        with patch("lib.matching.best_match", return_value=match(7.0)):
            self.a.put(
                "/api/preferences", json={"roles": ["Developer"]}
            ).raise_for_status()
        with SessionLocal.begin() as db:
            self.assertIsNone(db.get(Match, (user_id, self.job_id)))
        with patch("lib.matching.best_match", return_value=match(7.1)):
            self.a.post("/api/sync").raise_for_status()
        self.assertEqual(self.job(self.a)["score"], 7.1)
        # Rows written before the cutoff release cannot bypass the API guard.
        with SessionLocal.begin() as db:
            db.get(Match, (user_id, self.job_id)).score = 7.0
        for suffix in ("", "?status=New"):
            self.assertNotIn(
                self.job_id,
                [item["id"] for item in self.a.get("/api/jobs" + suffix).json()],
            )
        with SessionLocal.begin() as db:
            db.get(Match, (user_id, self.job_id)).status = "Saved"
        self.assertFalse(self.job(self.a)["recommended"])

    def test_upgrade_presets(self):
        upgraded = self.a.put(
            "/api/settings",
            json={
                "presets": [
                    {
                        "name": "Old",
                        "filters": {"experience": ["senior"], "remote": True},
                    }
                ]
            },
        )
        filters = upgraded.json()["presets"][0]["filters"]
        self.assertNotIn("experience", filters)
        self.assertTrue(filters["remote"])
        for change in (
            {"pay": "minimum", "amount": "0"},
            {"pay": "minimum", "amount": "$1"},
            {"currency": "invalid"},
        ):
            self.assertEqual(
                self.a.put(
                    "/api/settings",
                    json={"presets": [{"name": "Test", "filters": change}]},
                ).status_code,
                422,
            )

    def test_private_settings(self):
        path = "/api/settings"
        preset = {
            "name": "Remote",
            "filters": {
                "remote": True,
                "minScore": 8,
                "from": "2026-03-01",
                "boards": ["Ashby", "Wellfound"],
                "visa": "yes",
                "pay": "minimum",
                "amount": "85000",
            },
        }
        appearance = {"theme": "forest", "accent": "#71B8AF", "presets": [preset]}
        self.assertEqual(TestClient(app).put(path, json=appearance).status_code, 401)
        saved = self.a.put(path, json=appearance)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["presets"][0]["filters"]["from"], "2026-03-01")
        self.assertEqual(
            saved.json()["presets"][0]["filters"]["boards"], ["Ashby", "Wellfound"]
        )
        second = self.b.put(path, json={"density": "compact"}).json()
        self.assertEqual(second["presets"], [])
        self.assertEqual(self.b.get("/api/me").json()["settings"], second)
        for invalid in (
            {"user_id": self.b.get("/api/me").json()["id"]},
            {"accent": "purple"},
            {"presets": [{"name": "Bad", "filters": {"minScore": 11}}]},
            {"presets": [{"name": "Bad", "filters": {"visa": "other"}}]},
            {"presets": [{"name": "Bad", "filters": {"to": "2026-02-31"}}]},
        ):
            self.assertEqual(self.a.put(path, json=invalid).status_code, 422)
        self.assertEqual(self.a.get("/api/me").json()["settings"], saved.json())
        reset = self.a.put(path, json={}).json()
        self.assertEqual(reset["presets"], [])
        self.assertEqual(reset["theme"], "light")
        self.assertEqual(self.b.get("/api/me").json()["settings"], second)

    @patch("lib.sync.refresh_catalog", return_value=1)
    def test_account_isolation(self, _refresh):
        self.assertEqual(TestClient(app).get("/api/jobs").status_code, 401)
        for client in (self.a, self.b):
            response = client.post(
                "/api/resume",
                data={
                    "label": "Design",
                    "text": "Python developer and designer using Figma",
                },
            )
            self.assertEqual(response.status_code, 202)
        resume = self.a.post(
            "/api/resume", data={"label": "Backend", "text": "Python developer Django"}
        ).json()
        resume_id = resume["user"]["resumes"][-1]["id"]
        self.assertEqual(self.b.get(f"/api/resume/{resume_id}").status_code, 404)
        self.assertEqual(self.b.delete(f"/api/resume/{resume_id}").status_code, 404)
        for client in (self.a, self.b):
            self.assertTrue(
                client.put("/api/preferences", json={"roles": ["Developer"]}).json()[
                    "onboarded"
                ]
            )
        self.assertEqual(self.job(self.a)["resume_label"], "Backend")
        self.assertGreater(self.job(self.a)["score"], self.job(self.b)["score"])
        path = f"/api/jobs/{self.job_id}"
        self.assertEqual(
            self.a.put(path + "/status", json={"status": "Saved"}).status_code, 200
        )
        self.assertFalse(_refresh.call_args.kwargs["force"])
        run = self.a.post("/api/sync").json()["job_id"]
        self.assertTrue(_refresh.call_args.kwargs["force"])
        result = self.a.get(f"/api/resume/status/{run}").json()
        self.assertEqual(result["status"], "completed")
        self.assertGreaterEqual(result["checked"], result["updated_count"])
        self.assertIn("Checked", result["message"])
        self.assertEqual(self.b.get(f"/api/resume/status/{run}").status_code, 404)
        self.assertEqual(self.job(self.a)["status"], "Saved")
        self.assertEqual(self.job(self.b)["status"], "New")
        changes = {
            "status": "Interviewing",
            "applied_at": "2026-11-21",
            "follow_up": "2026-12-22",
            "notes": "private note",
        }
        self.assertEqual(self.a.patch(path, json=changes).status_code, 200)
        self.assertEqual(self.job(self.a)["notes"], changes["notes"])
        self.assertEqual(self.job(self.a)["follow_up"], changes["follow_up"])
        self.assertFalse(self.job(self.b)["notes"])
        self.assertIsNone(self.job(self.b)["follow_up"])
        self.assertEqual(
            self.a.post(path + "/tailor").json()["resume_label"], "Backend"
        )
        self.assertEqual(self.b.post(path + "/tailor").json()["resume_label"], "Design")
        self.assertEqual(
            self.a.patch(path, json={"feedback": "Low pay"}).status_code, 409
        )
        self.a.delete(path)
        self.assertEqual(
            self.a.patch(path, json={"feedback": "Wrong stack"}).status_code, 200
        )
        self.assertEqual(self.job(self.a)["feedback"], "Wrong stack")
        self.assertFalse(self.job(self.b)["feedback"])
        self.assertEqual(self.job(self.b)["status"], "New")
        self.assertEqual(self.a.post("/api/auth/logout").status_code, 204)
        self.assertEqual(self.a.get("/api/resume").status_code, 401)


if __name__ == "__main__":
    unittest.main()
