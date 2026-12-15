"""Offline checks for résumé selection, account feedback, and listing flags."""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from lib.matching import best_match, prepare_feedback, prepare_resumes


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.resumes = prepare_resumes([
            SimpleNamespace(id=1, text="Software engineer, Python Django, 3 years of experience"),
            SimpleNamespace(id=2, text="Product designer with Figma and user research"),
        ])
        self.preferences = {"roles": ["Software Engineer"]}
        self.job = SimpleNamespace(
            title="Senior Software Developer", snippet="Python Django", salary="$95k – $120k",
            location="", remote=False, company="Widgets", posted_at=None, reposts=0,
        )

    def score(self, feedback=()):
        return best_match(self.job, self.resumes, self.preferences, feedback)

    def test_sparse_role_and_resume_selection(self):
        self.job.snippet = ""
        sparse = self.score()
        self.assertEqual(sparse["resume_id"], 1)
        self.assertIn("Matches your target role", sparse["analysis"]["why"])
        self.assertLess(sparse["score"], 10)
        self.job.title = "Product Designer"
        self.job.snippet = "Figma and user research. Framer is a plus."
        result = self.score()
        self.assertEqual(result["resume_id"], 2)
        self.assertEqual(result["analysis"]["missing_skills"], ["Framer"])

    def test_dismissal_signals_are_local_and_explained(self):
        baseline = self.score()
        for reason in ("Wrong stack", "Too senior", "Low pay", "Not interested in company"):
            with self.subTest(reason=reason):
                signals = prepare_feedback([(reason, self.job, {})])
                affected = self.score(signals)
                self.assertLess(affected["score"], baseline["score"])
                self.assertGreater(len(affected["analysis"]["why"]), len(baseline["analysis"]["why"]))
                self.assertEqual(self.score(), baseline)

    def test_unrelated_pay_and_stack_are_ignored(self):
        signals = prepare_feedback([
            ("Low pay", self.job, {}),
            ("Wrong stack", self.job, {"missing_skills": ["Java"]}),
        ])
        for pay in ("$121,000", "$100/hr", "€80,000", "", "Negotiable"):
            self.job.salary = pay
            self.assertEqual(self.score(signals), self.score())
        self.job.salary = "$90,000 - $117,000"
        self.assertLess(self.score(signals)["score"], self.score()["score"])

    def test_flags_depend_on_evidence(self):
        self.assertEqual(self.score()["analysis"]["red_flags"], [])
        self.job.snippet = "5+ years of experience. Citizenship required. UTC+2. Weekend shifts."
        self.preferences["dealbreakers"] = ["weekend shifts"]
        self.job.posted_at = datetime.now(timezone.utc) - timedelta(days=30)
        self.job.reposts = 2
        result = self.score()
        self.assertLessEqual(result["score"], 2.0)
        flags = " ".join(result["analysis"]["red_flags"]).lower()
        for keyword in ("5 years", "citizenship", "time zone", "30 days", "reposted", "weekend shifts"):
            self.assertIn(keyword, flags)


if __name__ == "__main__":
    unittest.main()
