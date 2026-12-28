"""Offline board contracts and a PostgreSQL refresh using isolated test feed keys."""

import os
import unittest
from datetime import datetime
from unittest.mock import Mock, patch
from uuid import uuid4

import requests
from sqlalchemy import delete, select

from lib import catalog
from lib.boards import Board, configured_boards
from lib.db import SessionLocal
from lib.dedup import merge_listings
from lib.job_access import requires_payment
from lib.models import FeedState, Listing

NOW = datetime(2026, 1, 20, 15)


class BoardTest(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, {"RAMLAL_BOARDS": "{}", "RAMLAL_SEARXNG_URL": ""}):
            self.boards = configured_boards()

    def fetch(self, key, payload):
        board = self.boards[key]
        method = "post" if board.provider == "Workday" else "get"
        with (
            patch("lib.boards.requests." + method) as send,
            patch("lib.catalog.utc_now", return_value=NOW),
        ):
            send.return_value.is_redirect = False
            send.return_value.json.return_value = payload
            jobs = catalog._fetch(key, board)
            self.assertEqual(send.call_count, 1)
            self.assertFalse(send.call_args.kwargs["allow_redirects"])
            self.assertEqual(send.call_args.args[0], board.url)
            return jobs, send.call_args.kwargs

    def test_exclude_paid_boards_even_when_syndicated(self):
        self.assertNotIn("Remote OK", catalog.FEEDS)
        for host in (
            "remoteok.com",
            "www.remoteok.io",
            "jobs.flexjobs.com",
            "remote.co",
            "theladders.com",
            "virtualvocations.com",
        ):
            self.assertTrue(
                requires_payment("Simplify", f"https://{host}/jobs/123", "")
            )
        self.assertFalse(
            requires_payment("Simplify", "https://remote.com/jobs/123", "")
        )
        with patch("lib.catalog.requests.get") as get:
            get.return_value.json.return_value = [
                {
                    "title": "Developer",
                    "url": "https://remoteok.com/remote-jobs/123",
                    "company_name": "Test",
                    "active": True,
                    "is_visible": True,
                }
            ]
            self.assertEqual(catalog._fetch("Simplify", catalog.FEEDS["Simplify"]), [])

    def test_payment_notices(self):
        url = "https://company.example/role"
        for notice in (
            "Pay $15 to apply",
            "Payment required",
            "Subscribe to apply",
            "You must pay an application fee.",
        ):
            self.assertTrue(requires_payment("Legacy", url, notice), notice)
        for notice in (
            "Never pay to apply.",
            "No subscription required to apply.",
            "No payment required.",
            "Paid internship",
        ):
            self.assertFalse(requires_payment("Legacy", url, notice), notice)

    def test_exclude_fees_but_keep_paid_work(self):
        rows = [
            {
                "title": "Paid internship",
                "jobUrl": "https://jobs.ashbyhq.com/linear/1",
                "descriptionPlain": "Paid leave. No application fee is required to apply.",
                "isPaid": True,
            },
            {
                "title": "Fee",
                "jobUrl": "https://jobs.ashbyhq.com/linear/2",
                "descriptionHtml": "<b>Paid subscription</b> required to apply.",
            },
            {
                "title": "Flag",
                "jobUrl": "https://jobs.ashbyhq.com/linear/3",
                "requiresPayment": True,
            },
            {
                "title": "Fee",
                "jobUrl": "https://jobs.ashbyhq.com/linear/4",
                "descriptionPlain": "Application fee: ₹500",
            },
        ]
        jobs, _ = self.fetch("Ashby/linear", {"jobs": rows})
        self.assertEqual([job["title"] for job in jobs], ["Paid internship"])

    @patch("lib.wellfound.requests.get")
    def test_wellfound_without_search_server(self, get):
        page = """
          <script type="application/ld+json">invalid</script>
          <script type="application/ld+json">
          {"@type":"ItemList","itemListElement":[
            {"item":{"@type":"JobPosting","title":"Full stack engineer",
              "url":"/jobs/122-developer?utm_source=role",
              "hiringOrganization":{"name":"Example Studio"},
              "employmentType":"FULL_TIME",
              "baseSalary":{"currency":"INR","value":{"minValue":800000,"maxValue":1000000,"unitText":"YEAR"}},
              "jobLocation":[{"address":{"addressLocality":"Pune","addressCountry":"IN"}}],
              "description":"<p>3 years of Python experience</p>","jobLocationType":"TELECOMMUTE"}},
            {"@type":"JobPosting","url":"/jobs/124-old","title":"Old","validThrough":"2020-03-01"},
            {"@type":"JobPosting","url":"/jobs/125-paid","title":"Paid","requiresPayment":true}
          ]}</script>
          <main>
            <a href="/jobs/122-developer">Duplicate</a>
            <a href="/jobs/124-old">Closed</a>
            <a href="/jobs/125-paid">Paywalled</a>
            <a href="https://unrelated.example/jobs/555">Unrelated site</a>
            <a href="/jobs/search">Search</a>
            <article>
              <a href="/company/acme">Acme</a>
              <a href="/jobs/123-engineer">Junior Engineer</a>
              Remote · 1 year of experience
            </article>
          </main>
        """
        get.side_effect = [
            Mock(status_code=200, text="User-agent: *\nAllow: /"),
            Mock(status_code=200, text=page),
        ]
        jobs = catalog._fetch("Wellfound", "software-engineer")
        self.assertIn("Wellfound", catalog.FEEDS)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(
            get.call_args.args[0], "https://wellfound.com/role/software-engineer"
        )
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["url"], "https://wellfound.com/jobs/122-developer")
        self.assertEqual(jobs[0]["location"], "Pune, IN")
        self.assertEqual(jobs[0]["company"], "Example Studio")
        self.assertEqual(jobs[0]["salary"], "INR 800,000 – 1,000,000 YEAR")
        self.assertIn("FULL-TIME", jobs[0]["snippet"])
        self.assertEqual(jobs[1]["company"], "Acme")
        for job in jobs:
            self.assertTrue(job["remote"])
            self.assertEqual(job["source"], "Wellfound")
            self.assertIn("experience", job["snippet"])

    @patch("lib.wellfound.requests.get")
    def test_wellfound_respects_robots_and_role_boundaries(self, get):
        get.return_value = Mock(status_code=200, text="User-agent: *\nDisallow: /role/")
        with self.assertRaises(PermissionError):
            catalog._fetch("Wellfound", "software-engineer")
        with self.assertRaises(ValueError):
            catalog._fetch("Wellfound", "../other")
        get.assert_called_once()
        self.assertEqual(get.call_args.args[0], "https://wellfound.com/robots.txt")

    @patch("lib.catalog.requests.get")
    def test_ashby_supplement_reuses_one_archive_request(self, get):
        self.assertIn("Ashby/handshake", self.boards)
        self.assertIn("Ashby/snowflake", self.boards)
        roles = [
            {
                "title": "Developer",
                "company_name": "Team",
                "is_visible": True,
                "active": True,
                "date_posted": 1000 - i,
                "url": f"https://example.org/jobs/{i}",
            }
            for i in range(500)
        ]
        get.return_value.json.return_value = roles + [
            {**roles[-1], "url": f"https://jobs.ashbyhq.com/team/{i}", "active": i > 0}
            for i in range(45)
        ]
        jobs = catalog._fetch("Simplify", catalog.FEEDS["Simplify"])
        get.assert_called_once()
        self.assertEqual(len(jobs), 540)
        self.assertEqual(jobs[500]["url"], "https://jobs.ashbyhq.com/team/1")
        self.assertEqual(jobs[-1]["source"], "Simplify")

    def test_ashby(self):
        rows = [
            {
                "title": f"Role {i}",
                "jobUrl": f"https://jobs.ashbyhq.com/linear/{i}",
                "isRemote": True,
                "publishedAt": 1000 + i,
                "descriptionHtml": "<p>Skills</p><script>no</script><p>Go</p>",
            }
            for i in range(125)
        ]
        rows.extend(
            [
                None,
                {
                    "title": "Hidden",
                    "isListed": False,
                    "jobUrl": rows[0]["jobUrl"],
                    "publishedAt": 4000,
                },
                {"title": "Invalid", "jobUrl": "javascript:bad", "publishedAt": 5000},
            ]
        )
        jobs, _ = self.fetch("Ashby/linear", {"jobs": rows})
        self.assertEqual(len(jobs), 120)
        self.assertEqual(jobs[0]["title"], "Role 124")
        self.assertEqual(jobs[0]["company"], "Linear")
        self.assertTrue(jobs[0]["remote"])
        self.assertEqual(jobs[0]["snippet"], "Skills\nGo")
        self.assertFalse(jobs[0]["auto_apply_ready"])

    def test_greenhouse_and_gitlab(self):
        self.boards["GitLab"] = catalog.FEEDS["GitLab"]
        for key, slug in [("GitLab", "gitlab"), ("Greenhouse/figma", "figma")]:
            jobs, _ = self.fetch(
                key,
                {
                    "jobs": [
                        {
                            "title": "Developer",
                            "absolute_url": f"https://job-boards.greenhouse.io/{slug}/jobs/123?gh_src=test",
                            "location": {"name": "Paris"},
                            "content": "&lt;p&gt;" + "Go " * 150 + "&lt;/p&gt;",
                            "first_published": "2025-11-10T10:00:00+01:00",
                        }
                    ]
                },
            )
            job = jobs[0]
            self.assertEqual(job["posted_at"], datetime(2025, 11, 10, 9))
            self.assertEqual(
                job["url"], f"https://boards.greenhouse.io/{slug}/jobs/123"
            )
            self.assertEqual(job["remote"], key == "GitLab")
            self.assertTrue(job["auto_apply_ready"])
            self.assertEqual(job["company"], self.boards[key].company)

    def test_lever(self):
        url = f"https://jobs.lever.co/spotify/{uuid4()}"
        jobs, _ = self.fetch(
            "Lever/spotify",
            [
                {
                    "text": "Engineer",
                    "applyUrl": url + "/apply",
                    "createdAt": 1704067200000,
                    "categories": {"location": "NY"},
                    "descriptionPlain": "Music",
                    "lists": [{"text": "Skills", "content": "<ul><li>Rust</li></ul>"}],
                }
            ],
        )
        self.assertEqual(jobs[0]["url"], url)
        self.assertEqual(jobs[0]["posted_at"], datetime(2024, 1, 1))
        self.assertIn("Rust", jobs[0]["snippet"])
        self.assertEqual(jobs[0]["location"], "NY")

    def test_workday(self):
        jobs, opts = self.fetch(
            "Workday/nvidia.wd5/NVIDIAExternalCareerSite",
            {
                "jobPostings": [
                    {
                        "title": "GPU",
                        "externalPath": "/job/US/GPU_42",
                        "locationsText": "US",
                        "postedOn": "Posted 2 Days Ago",
                    },
                    {"title": "Skip", "externalPath": "//other.example/test"},
                ]
            },
        )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(
            jobs[0]["url"],
            "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/US/GPU_42",
        )
        self.assertEqual(jobs[0]["posted_at"], datetime(2026, 1, 18))
        self.assertEqual(opts["json"]["searchText"], "")
        self.assertEqual(opts["json"]["limit"], 20)

    def test_smartrecruiters(self):
        jobs, _ = self.fetch(
            "SmartRecruiters/Visa",
            {
                "content": [
                    {
                        "name": "Developer",
                        "id": "123",
                        "location": {"city": "London", "country": "GB"},
                        "department": {"label": "Risk"},
                        "releasedDate": "2025-03-01T00:00:00Z",
                    }
                ]
            },
        )
        self.assertEqual(jobs[0]["url"], "https://jobs.smartrecruiters.com/Visa/123")
        self.assertEqual(jobs[0]["location"], "London, GB")
        self.assertEqual(jobs[0]["snippet"], "Risk")

    def test_public_search_opt_in_and_domain_filter(self):
        self.assertFalse(
            any(board.provider == "LinkedIn" for board in self.boards.values())
        )
        with patch.dict(
            os.environ,
            {
                "RAMLAL_SEARCH_QUERY": "design",
                "RAMLAL_SEARXNG_URL": "http://localhost:8888/",
            },
        ):
            self.boards = configured_boards()
        payload = {
            "results": [
                {
                    "title": "Acme hiring Designer in Pune | LinkedIn",
                    "url": "https://in.linkedin.com/jobs/view/design-123?trk=test",
                },
                {
                    "title": "Designer at Acme • Remote | Wellfound",
                    "url": "https://wellfound.com/jobs/44-design",
                },
                {"title": "Unknown", "url": "https://wellfound.com.example/jobs/44"},
                {"title": "Search", "url": "https://www.linkedin.com/jobs/search"},
            ]
        }
        for provider in ("LinkedIn", "Wellfound"):
            key = next(k for k, v in self.boards.items() if v.provider == provider)
            jobs, opts = self.fetch(key, payload)
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["company"], "Acme")
            self.assertEqual(jobs[0]["title"], "Designer")
            self.assertEqual(jobs[0]["source"], provider)
            self.assertTrue(opts["params"]["q"].startswith("design site:"))
            self.assertEqual(opts["params"]["format"], "json")
            self.assertNotIn("X-API-Key", opts["headers"])

    @patch("lib.catalog.requests.get")
    def test_free_remote_boards(self, get):
        for source, row in (
            (
                "Jobicy",
                {
                    "url": "https://jobicy.com/jobs/41-dev",
                    "jobTitle": "Developer",
                    "companyName": "Test",
                    "jobType": ["full-time"],
                    "jobGeo": "EU",
                    "annualSalaryMin": 75000,
                    "annualSalaryMax": 92000,
                    "salaryCurrency": "EUR",
                    "jobDescription": "<p>Requires 3 years of experience.</p>",
                },
            ),
            (
                "Remotive",
                {
                    "url": "https://remotive.com/remote-jobs/developer/4",
                    "title": "Developer",
                    "company_name": "Test",
                    "job_type": "full_time",
                    "candidate_required_location": "EU",
                    "salary": "EUR 75000 - 92000",
                    "description": "<p>Requires 3 years of experience.</p>",
                },
            ),
        ):
            get.return_value.json.return_value = {
                "jobs": [row, {**row, "requiresPayment": True}]
            }
            (job,) = catalog._fetch(source, catalog.FEEDS[source])
            self.assertTrue(job["remote"])
            self.assertEqual(job["source"], source)
            self.assertEqual(job["location"], "EU")
            self.assertIn("92000", job["salary"])
            self.assertIn("full-time", job["snippet"])
            self.assertIn("3 years", job["snippet"])
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])

    def test_public_hiring_posts_require_actionable_links(self):
        with patch.dict(
            os.environ,
            {
                "RAMLAL_SEARXNG_URL": "https://search.example",
                "RAMLAL_SEARCH_QUERY": "backend",
            },
        ):
            self.boards = configured_boards()
        for provider, post in (
            (
                "LinkedIn posts",
                "https://www.linkedin.com/posts/recruiter_hiring-activity-839458",
            ),
            ("X", "https://x.com/hiring_team/status/12345"),
        ):
            key = next(k for k, v in self.boards.items() if v.provider == provider)
            apply_url = "https://boards.greenhouse.io/acme/jobs/393939"
            content = f"We're hiring a Backend Engineer at Acme. Apply now {apply_url}."
            invalid = [
                {"url": post, "content": "Hiring a developer. DM me."},
                {"url": post, "content": f"We are not hiring. {apply_url}"},
                {
                    "url": post,
                    "content": content.replace(apply_url, "https://example.com/"),
                },
                {"url": "https://untrusted.example/posts/123", "content": content},
                {"url": post, "content": content + " Pay $20 to apply."},
            ]
            jobs, _ = self.fetch(key, {"results": invalid})
            self.assertEqual(jobs, [])
            jobs, opts = self.fetch(
                key, {"results": invalid + [{"url": post, "content": content}]}
            )
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["title"], "Backend Engineer")
            self.assertEqual(jobs[0]["company"], "Acme")
            self.assertEqual(jobs[0]["source"], provider)
            self.assertEqual(jobs[0]["url"], apply_url)
            self.assertTrue(opts["params"]["q"].startswith('backend "hiring"'))
            self.assertEqual(opts["params"]["format"], "json")

    def test_board_compensation(self):
        jobs, _ = self.fetch(
            "Ashby/linear",
            {
                "jobs": [
                    {
                        "title": "Developer",
                        "jobUrl": "https://jobs.ashbyhq.com/linear/1",
                        "compensation": {"compensationTierSummary": "$130k - $165k"},
                    }
                ]
            },
        )
        self.assertEqual(jobs[0]["salary"], "$130k - $165k")
        jobs, _ = self.fetch(
            "Lever/spotify",
            [
                {
                    "text": "Developer",
                    "hostedUrl": "https://jobs.lever.co/spotify/3535",
                    "salaryRange": {
                        "min": 90000,
                        "max": 135000,
                        "interval": "per-year",
                        "currency": "USD",
                    },
                }
            ],
        )
        self.assertEqual(jobs[0]["salary"], "USD 90,000 – 135,000 per-year")

    def test_operator_board_map(self):
        with (
            patch.dict(
                os.environ,
                {"RAMLAL_BOARDS": '{"Ashby":{"a.io":"A","../bad":"Bad"},"Workday":{}}'},
            ),
            self.assertLogs("lib.boards", level="WARNING"),
        ):
            boards = configured_boards()
        self.assertEqual(boards["Ashby/a.io"].company, "A")
        self.assertNotIn("Ashby/linear", boards)
        self.assertNotIn("Ashby/../bad", boards)
        self.assertIn("Lever/spotify", boards)
        self.assertFalse(any(board.provider == "Workday" for board in boards.values()))


class RefreshTest(unittest.TestCase):
    def test_failed_and_empty_boards_do_not_block_shared_refresh(self):
        token = uuid4().hex
        url = f"https://jobs.ashbyhq.com/company/{token}"
        feeds = {
            token + path: Board(
                "Ashby", "Company", token, "https://example.org/" + path
            )
            for path in ("limited", "up", "empty")
        }

        def cleanup():
            with SessionLocal.begin() as db:
                db.execute(delete(FeedState).where(FeedState.source.in_(feeds)))
                db.execute(
                    delete(Listing).where(Listing.url.in_([url, url + "/application"]))
                )

        self.addCleanup(cleanup)

        def respond(endpoint, **kwargs):
            if endpoint.endswith("/limited"):
                response = requests.Response()
                response.status_code = 429
                response.headers["Retry-After"] = "3600"
                return response
            response = Mock(is_redirect=False)
            rows = (
                []
                if endpoint.endswith("/empty")
                else [
                    {
                        "jobUrl": url,
                        "title": "Engineer",
                        "descriptionPlain": "Python",
                    }
                ]
            )
            response.json.return_value = {"jobs": rows}
            return response

        with SessionLocal.begin() as db:
            old = Listing(url=url + "/application", source="Simplify", title="Old")
            db.add(old)
            db.flush()
            original_id = old.id
        with (
            patch.dict(catalog.FEEDS, feeds, clear=True),
            patch("lib.boards.requests.get", side_effect=respond) as send,
        ):
            stats = {}
            self.assertEqual(catalog.refresh_catalog(Mock(), stats=stats), 2)
            self.assertEqual(
                stats,
                {
                    "total": 3,
                    "refreshed": 2,
                    "cached": 0,
                    "unavailable": 1,
                    "returned": 1,
                },
            )
            self.assertEqual(catalog.refresh_catalog(Mock(), stats=stats), 2)
            self.assertEqual(
                stats,
                {
                    "total": 3,
                    "refreshed": 0,
                    "cached": 2,
                    "unavailable": 1,
                    "returned": 0,
                },
            )
            self.assertEqual(send.call_count, 3)
            self.assertEqual(catalog.refresh_catalog(Mock(), force=True), 2)
            self.assertEqual(send.call_count, 5)

        with SessionLocal.begin() as db:
            merge_listings(
                db,
                [
                    {
                        "url": url + "?utm_source=feed",
                        "source": "Simplify",
                        "title": "Summary",
                    }
                ],
            )
            job = db.scalars(
                select(Listing).where(Listing.url.in_([url, url + "/application"]))
            ).one()
            self.assertEqual(job.id, original_id)
            self.assertEqual(job.snippet, "Python")
            self.assertEqual(job.source, "Ashby")
            self.assertEqual(job.title, "Engineer")
