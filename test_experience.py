"""Screening takes place locally, before a recommendation can enter the inbox."""

import unittest
from datetime import date
from types import SimpleNamespace

from lib.experience import Requirement, requirement, resume_months
from lib.matching import prepare_resumes, recommendation


class ExperienceTest(unittest.TestCase):
    def test_dates(self):
        today = date(2026, 1, 10)
        for text, count in (
            (
                "Employment history\nA Jan 2022 - Dec 2023\nB 02/2023 – 12/2024\nC Aug 2025 to present",
                41,
            ),
            ("Software developer 2021-2023", 24),
            ("Experience\nExample 2024-01 – 2024-12", 12),
            (
                "Work Experience\nEngineer Jun 2023 -\nPresent\nEducation\n2017 - 2020",
                31,
            ),
            ("Education\nB.Tech 2016 - 2020\nProjects\nApp 2021 - 2025", None),
            ("Internships\nJuly 2024 – Sep 2024\nSKILLS\nJavaScript", 3),
            ("A developer with 3 years and 6 months of professional experience", 42),
            ("Total experience: 2.5 yrs", 30),
            ("Software developer, 3+ YOE", 36),
            ("New graduate. Python.", 0),
            ("No prior experience", 0),
            ("Engineer, strong communication skills", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(resume_months(text, today), count)

    def test_requirements(self):
        for title, text, expected in (
            ("Senior Engineer", "3+ years of professional experience", Requirement(36)),
            (
                "Senior Engineer",
                "5 years of experience preferred",
                Requirement(48, inferred=True),
            ),
            (
                "Developer",
                "Must be at least 18 years old. Experience: 2-4 years",
                Requirement(24, 48),
            ),
            (
                "Developer",
                "Required: 18 months of development experience",
                Requirement(18),
            ),
            ("Developer", "Up to 6 months of experience", Requirement(0, 6)),
            ("Developer", "2+ YOE", Requirement(24)),
            ("Developer", "1 year and 6 months experience", Requirement(18)),
            (
                "Developer",
                "Founded 20 years ago. 5 years of experience is a plus.",
                Requirement(),
            ),
            ("Intern", "No prior experience required", Requirement(0)),
            (
                "Developer",
                "2 years’ experience required, 5 years preferred.",
                Requirement(24),
            ),
            (
                "Developer",
                "4 years of experience preferred, 1 year of experience required.",
                Requirement(12),
            ),
            ("Developer (0–2 years)", "", Requirement(0, 24)),
            ("Staff Engineer", "", Requirement(84, inferred=True)),
        ):
            with self.subTest(title=title, text=text):
                self.assertEqual(requirement(title, text), expected)
        self.assertFalse(Requirement(0, 6).accepts(7))
        self.assertFalse(Requirement(36).accepts(None))
        self.assertTrue(Requirement(36).accepts(36))
        self.assertTrue(Requirement().accepts(None))

    def test_screening(self):
        resumes = prepare_resumes(
            [
                SimpleNamespace(
                    id=1,
                    text="Software Engineer Python Django SQL with 2 years experience",
                ),
                SimpleNamespace(
                    id=2, text="Backend Developer Python SQL with 4 years experience"
                ),
            ]
        )
        listing = SimpleNamespace(
            title="Software Engineer",
            snippet="Python Django SQL. 3 years of experience",
            company="Example",
            remote=False,
            location="Boston",
            salary="",
        )
        prefs = {"roles": ["Software engineer"]}
        # A résumé that clears the years check can still miss the score cutoff.
        weak = prepare_resumes(
            [
                SimpleNamespace(
                    id=3, text="Backend Developer Python with 4 years experience"
                )
            ]
        )
        self.assertIsNone(recommendation(listing, weak, prefs, 8))
        result = recommendation(listing, resumes, prefs, 8)
        self.assertEqual(result["resume_id"], 2)
        self.assertEqual(result["analysis"]["resume_months"], 48)
        self.assertEqual(result["analysis"]["required_months"], 36)
        self.assertEqual(result["analysis"]["screened_revision"], 8)
        for filters in (
            {"locations": ["Paris"]},
            {"remote": "remote"},
            {"dealbreakers": ["Example"]},
            {"roles": ["Designer"]},
        ):
            self.assertIsNone(recommendation(listing, resumes, {**prefs, **filters}, 8))
        listing.snippet = "5+ years of experience"
        self.assertIsNone(recommendation(listing, resumes, prefs, 8))
        listing.snippet = "0-2 years of experience"
        self.assertEqual(recommendation(listing, resumes, prefs, 8)["resume_id"], 1)
        listing.title = "Sales Engineer"
        self.assertIsNone(recommendation(listing, resumes, prefs, 8))
        listing.title = "Florist"
        self.assertIsNone(recommendation(listing, resumes, {}, 8))

    def test_region_aliases_and_metadata_do_not_erase_valid_role_matches(self):
        resumes = prepare_resumes(
            [
                SimpleNamespace(
                    id=1, text="Software Engineer Python, 2 years of experience"
                )
            ]
        )
        listing = SimpleNamespace(
            title="SDE1",
            company="Example",
            location="Bengaluru",
            remote=False,
            salary="",
            source="Simplify",
            snippet="Category: Software\nDegrees: Bachelor's, Master's\nSponsorship: Other",
        )
        prefs = {"roles": ["Software Engineer"], "locations": ["Bangalore"]}
        self.assertGreater(recommendation(listing, resumes, prefs, 1)["score"], 7)
        self.assertIsNone(
            recommendation(listing, resumes, {**prefs, "locations": ["USA"]}, 1)
        )
        listing.location = "Austin, TX"
        self.assertIsNotNone(
            recommendation(listing, resumes, {**prefs, "locations": ["USA"]}, 1)
        )
        listing.snippet += "\nMust have 5 years of experience"
        self.assertIsNone(
            recommendation(listing, resumes, {"roles": ["Software engineer"]}, 1)
        )

    def test_separate_roles_and_early_career_feeds(self):
        resumes = prepare_resumes(
            [
                SimpleNamespace(
                    id=1, text="Software engineer Python, 2 years of experience"
                ),
                SimpleNamespace(
                    id=2, text="Software engineer Django 7 years of experience"
                ),
            ]
        )
        listing = SimpleNamespace(
            title="Product Designer",
            snippet="",
            company="Acme",
            source="",
            remote=True,
            location="",
            salary="",
        )
        roles = {"roles": ["Software engineer", "Product designer"]}
        self.assertIsNone(recommendation(listing, resumes, roles, 1))
        listing.title = "Software Engineer"
        listing.source = "Simplify"
        self.assertEqual(recommendation(listing, resumes, roles, 1)["resume_id"], 1)
        listing.source = "Simplify Internships"
        self.assertIsNone(recommendation(listing, resumes, roles, 1))
        internship = {"roles": ["Software engineering internship"]}
        self.assertEqual(
            recommendation(listing, resumes, internship, 1)["resume_id"], 1
        )
        listing.source = "Ashby"
        self.assertIsNone(recommendation(listing, resumes, internship, 1))
