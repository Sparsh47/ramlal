"""Local tailoring must use the selected résumé as its only candidate evidence."""

import unittest
from types import SimpleNamespace

from lib.tailoring import tailor


class TailoringTest(unittest.TestCase):
    listing = SimpleNamespace(
        title="Data engineer",
        company="Example",
        snippet="Python, PostgreSQL and Kubernetes. Support 90 million users.",
    )

    def draft(self, text):
        return tailor(self.listing, SimpleNamespace(text=text, label="Data"))

    def test_relevant_evidence_only(self):
        text = """Designed a logo for a print publication.
        • Reduced reporting time by 31% using Python and PostgreSQL.
        • Created a Python dashboard for finance.
        • Created a Python dashboard for finance.
        • Implemented a daily data export using PostgreSQL.
        • Managed support requests for help@example.org."""
        result = self.draft(text)
        self.assertEqual(result["resume_label"], "Data")
        self.assertEqual(len(result["rewrites"]), 3)
        self.assertEqual(
            result["rewrites"][0]["rewrite"],
            "Used Python and PostgreSQL to reduce reporting time by 31%.",
        )
        for item in result["rewrites"]:
            self.assertIn(item["original"], text)
            self.assertNotEqual(item["original"], item["rewrite"])
        self.assertIn("31%", result["outreach"])
        self.assertIn("Data engineer role at Example", result["outreach"])
        for unsupported in ("90 million", "Kubernetes", "help@example.org", "logo"):
            self.assertNotIn(unsupported, str(result))

    def test_sparse_resume(self):
        result = self.draft("Skills: Python, SQL, HTML")
        self.assertEqual(len(result["rewrites"]), 1)
        self.assertIn("Python", result["outreach"])
        self.assertNotIn("PostgreSQL", str(result))
        self.assertNotIn("Kubernetes", str(result))
        no_evidence = self.draft(
            "No prior experience with Kubernetes.\n"
            "Skills: not yet familiar with Kubernetes, PostgreSQL.\n"
            "Built an app without Kubernetes."
        )
        self.assertEqual(no_evidence["rewrites"], [])
        self.assertNotIn("Kubernetes", no_evidence["outreach"])

    def test_preserve_contribution_and_metrics(self):
        result = self.draft("Helped build an audit pipeline using Python.")
        self.assertIn("help build", result["rewrites"][0]["rewrite"])
        self.assertIn("I helped build", result["outreach"])
        self.assertNotIn("I built", result["outreach"])


if __name__ == "__main__":
    unittest.main()
