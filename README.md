# Ramlal

Ramlal pairs a React job inbox with a FastAPI service and PostgreSQL. Public feeds, résumé parsing, personal scoring, explanations and tailoring work without provider accounts or payment. The signed-out demo uses fictional roles, salaries and résumé evidence. Its apply links open company careers pages. Signing in switches to the shared live catalog and your private workspace.

## Run locally

Use Python 3.12, Node.js 22.12+ or 24, and PostgreSQL 15+ with Docker Compose or an existing database. Run these commands from the repository root.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
docker compose up -d db
docker compose exec -T db pg_isready -U jobagent -d jobsdb
.venv/bin/python -m lib.migrate up
.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8002 --reload --reload-dir api --reload-dir lib
```

Wait for PostgreSQL to accept connections before migrating. Set `DATABASE_URL` in the root `.env` if using a different database. In another terminal from the root, run

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open the Vite address on port 5173. The development proxy forwards `/api` to port 8002. `GET /api/health` returns `{"status":"ok"}`. Choose **Sign in → Create account**, add named PDFs or paste résumé text, then enter target roles, locations, work arrangement and dealbreakers. The first scoring run starts on completion. Add more versions in **Account → Profile & preferences**. PDFs need a readable text layer, up to 10 MB and 50 pages. The text limit is 150,000 characters.

For deployment, serve the frontend build and proxy `/api` on the same site. Disable response buffering for `/api/events`. A separate same-site API can use `VITE_API_URL` in `frontend/.env` at build time and comma-separated exact browser origins in `FRONTEND_URLS`. Enable `COOKIE_SECURE=1` for HTTPS. Passwords use scrypt. Session cookies are HttpOnly, SameSite=Lax, revocable at logout and valid for 30 days. The application uses email/password accounts and has no configured OAuth provider.

On Vercel, use `frontend` as the project root and set `VITE_API_URL` to the HTTPS backend origin. The Vercel configuration proxies `/api` to that origin and builds the browser client with relative URLs so sign-in and live events use first-party cookies. Include the production frontend origin in FastAPI's `FRONTEND_URLS`.

## Work in the inbox

| Shortcut | Action |
| --- | --- |
| J / K or ↓ / ↑ | Move through jobs |
| S | Save or unsave |
| X | Dismiss or restore |
| A | Open the application link and mark applied |
| / | Focus search |
| Cmd/Ctrl + K | Open commands, navigation and themes |
| ? | Show shortcuts |

**Apply now** opens a listing and records the stage. Complete the application on the employer’s site. **Pipeline** supports board and table layouts, stage edits, private notes, application dates and in-app follow-up reminders. **Appearance & layout** controls themes, custom accent, density, modules, sorting and preset removal. Use **Filters** to save a preset.

### How jobs reach your inbox

Each sync estimates total work experience separately for each résumé. **Profile & preferences** shows each estimate. Use work dates such as `Jan 2022 – Dec 2023` or `Jan 2024 – Present` under a work experience heading. Overlapping jobs count once. A stated total can cover work omitted from a short résumé. Text extraction and date parsing are approximate. Check the estimate after uploading.

Only jobs scoring **above 7.0 out of 10** after feedback and rounding qualify for the inbox. A 7.0 is excluded and 7.1 qualifies. The minimum score control can narrow the results further. Clearing filters always restores the same cutoff. Saved jobs and application history stay accessible separately.

Public jobs are fetched into a shared catalog without sending personal information to the boards. The server screens matches locally before adding recommendations. It checks target roles, work arrangement, on-site location, dealbreakers and résumé evidence. To see internships when you specify roles, include a target such as `Software engineering internship`. A technical stack can clarify a role. For example, a frontend search can match a React.js engineer or a software engineer whose posting mentions React. An explicit backend title still takes precedence.

The first recognized required experience minimum or range takes priority. The parser skips common optional qualifications, employer history and leave benefits. When years are missing, new graduate and intern roles default to 0–2 years, mid-level to 2+ years, senior to 4+ years and staff or principal to 7+ years. A junior title or inclusion in the Simplify archive alone imposes no upper limit. These estimates may differ from employer expectations.

When the résumé has no readable dates or stated experience, jobs with a positive minimum are withheld. Roles without a recognized minimum can appear if there is relevant evidence. The best eligible résumé supplies the score. **Match analysis** shows both the estimate and available job requirements. A profile update triggers a new check. Saved jobs and applications stay in **Saved** and **Pipeline** even if they no longer qualify. The submission agent skips jobs outside the current recommendations.

**Filters** supports multiple boards, visa sponsorship, salary, job type, freshness, location, work mode, status, score and dates. Each card shows the application board and discovery source where available. For example, an **Ashby via Simplify** listing matches either selection. Sponsorship uses explicit wording and has a separate **Not stated** choice. Always confirm the policy with the employer. A salary minimum compares the upper end of the advertised range in the selected currency and pay period. It does not convert currencies. Filters can be saved as presets. Older presets retain their supported choices and drop the retired manual experience filter.

The local scorer weighs recognized skills, role and description overlap and stated preferences. Dismissal reasons adjust subsequent scoring for that account. Restoring a job removes its signal. Feedback about pay uses comparable ranges. Gaps describe missing résumé evidence. Tailoring ranks existing résumé lines against the role and rewrites them conservatively. Sparse résumés may yield fewer than two suggestions. Flags for age, reposts, experience, citizenship and time zones are cues for review.

## Sync and integrations

Each signed-in, onboarded workspace syncs once when the board opens. Concurrent tabs join an existing run. Initial onboarding already queues a sync. The full-screen progress view includes a memory game and can be minimized with **Run in background** or Escape. Opening and manual syncs show results automatically. Other background updates wait for an explicit click.

**Sync details** in the footer shows the catalog volume, new catalog entries over 24 hours, feed outcomes, screening exclusions and last recorded scheduled or CLI run. An exclusion is attributed to the first failed check. The scanned count includes previously seen jobs. The goal is **20 unique first-time recommendations per account in a rolling 24 hours**. New matches can include previously posted jobs. The daily count records deliveries even if a job is later dismissed or preferences change. Existing matches at upgrade have an unknown first delivery date and do not count toward the goal. **Filters → Matched in the last 24h** shows current matches by delivery date. **Date posted** uses the public listing date when available.

FastAPI checks the durable queue on startup and checks for due accounts once a minute. Set `RAMLAL_SYNC_INTERVAL_HOURS` to 1–8760 hours (default 24) or 0 to disable the built-in timer. Below goal, the timer uses the shorter of four hours and the configured interval. A failed sync backs off for 15 minutes. A scheduled run with zero available sources can retry after an hour. Profile edits and board opens do not postpone the scheduled fetch. Reaching 20 never caps recommendations. Supply varies with postings and filters, and the score and experience checks apply even below goal.

Board opens, scheduled runs and profile edits reuse feeds for an hour. **Sync jobs** requests fresh listings, subject to cooldowns and ongoing fetches. Remotive is limited to one request every six hours. Run `.venv/bin/python main.py --sync` for a shared fetch and scoring across onboarded accounts. Feed workers use independent leases, bounded retries and a 24-second fetch budget across six workers. Missed boards get priority on a subsequent run. A failed feed keeps previously ingested listings. Server-sent events and polling deliver per-account progress.

| Integration | Choice and fallback |
| --- | --- |
| Arbeitnow, GitLab Greenhouse, Simplify | Direct public JSON avoids browser rendering and API keys. Allow `www.arbeitnow.com`, `boards-api.greenhouse.io` and `raw.githubusercontent.com`. Each feed can succeed independently. The Simplify new-grad and internship archives each contribute up to 500 recent active listings and 40 additional Ashby links from the same download. The inbox labels these links **Ashby via Simplify** until a direct board provides details. |
| Remotive and Jobicy | The free public remote job feeds at `remotive.com` and `jobicy.com` supply up to 100 listings each. Cards attribute the source and link to its listing. |
| Ashby, Greenhouse, Lever | Public posting APIs provide full descriptions in a single board request. Allow `api.ashbyhq.com`, `boards-api.greenhouse.io` and `api.lever.co`. |
| Workday, SmartRecruiters | Use the employer portal’s public listing search and the public postings API at `api.smartrecruiters.com`. Allow the configured Workday hosts, initially `nvidia.wd5.myworkdayjobs.com` and `adobe.wd5.myworkdayjobs.com`. Coverage depends on each portal. These summaries can lack full descriptions, so matching uses available fields. |
| Wellfound role page | The shared sync checks the public role page on `wellfound.com` after checking robots.txt. It reads structured job data and public job cards without signing in. It skips the page if access is restricted. |
| LinkedIn and X hiring posts | Optional SearXNG search checks public, indexed posts. Only hiring posts with a recognizable role and a direct individual application link to Ashby, Greenhouse, Lever, LinkedIn or Wellfound are eligible. Profiles, messages, shortened links and posts without a usable application link are skipped. No social account login or paid API is used. |
| LinkedIn and Wellfound search | Optional self-hosted SearXNG JSON search returns indexed job links and snippets. Only links to individual listings on the selected site are accepted. No account login, browser, résumé or user preference is sent to search. |
| PostgreSQL, PyMuPDF, scoring and tailoring | Local queries and computation keep private data off third-party servers during normal use. |
| Lever and Greenhouse job detail | The original discovery CLI prefers native structured descriptions from `api.lever.co` and `boards-api.greenhouse.io`. It keeps the search snippet if content is unavailable. |
| Wellfound and LinkedIn | Optional local Playwright MCP handles client-rendered descriptions in the original discovery workflow. Wellfound tries rendering first, then direct extraction. LinkedIn prefers static extraction. If a provider blocks requests or rate-limits the renderer, the original search snippet remains available. |

Canonical URLs and matching company, title, location and sufficiently detailed normalized content identify syndicated jobs. Distinct requisitions with similar short descriptions stay separate. A publication date advancing by at least seven days from the same provider can count as a repost. The UI flags listings at 30 days or two reposts.

### Free applications

Discovery excludes Remote OK and links to FlexJobs, Remote.co, The Ladders and Virtual Vocations, including links distributed by other feeds. It also skips listings with explicit payment flags or recognized applicant fee notices. Paid internships and free applications on sites with optional upgrades remain eligible. A fee disclosed only after a redirect or sign-in can still escape detection.

After deployment, previously imported matches from excluded sources disappear from new recommendations. Saved jobs and application history remain available for reference. The agent skips excluded listings.

### Configure shared discovery

The default sync checks the public feeds above and these employer boards. It takes up to 120 listings per added board, sorted by publication date when available. Workday uses the first page of 20 and SmartRecruiters returns up to 40. These are selected employers, not an index of every company using each platform.

| Provider | Default employer identifiers |
| --- | --- |
| Ashby | `linear`, `ramp`, `handshake`, `notion`, `snowflake`, `cerebras`, `nooks`, `ema`, `applied`, `shield`, `openai`, `posthog`, `supabase`, `deel`, `perplexity`, `replit`, `cursor`, `elevenlabs` |
| Greenhouse | `cloudflare`, `figma`, `stripe`, `databricks`, `coinbase`, `mongodb`, `rubrik`, `phonepe`, `razorpaysoftwareprivatelimited`, `postman`, `airbnb`, `datadog`, `pinterest`, `dropbox`, `okta`, `twilio`, plus the original `gitlab` feed |
| Lever | `spotify`, `zoox` |
| SmartRecruiters | `Visa`, `BoschGroup` |
| Workday | `nvidia.wd5/NVIDIAExternalCareerSite`, `adobe.wd5/external_experienced` |

Set `RAMLAL_BOARDS` to a JSON object mapping provider names to board identifiers and display names. Each supplied provider replaces its default list. Omit a provider to keep its defaults or use an empty object to disable its extra boards. Arbeitnow, GitLab and Simplify remain enabled. Use the case-sensitive identifier from the careers URL. For Workday, combine the tenant and cluster before `.myworkdayjobs.com` with the site name, omitting locale segments such as `en-US`. Use only public portals that permit this access.

```sh
heroku config:set RAMLAL_BOARDS='{"Ashby":{"linear":"Linear","ramp":"Ramp","handshake":"Handshake"}}'
```

Wellfound defaults to `https://wellfound.com/role/software-engineer`. Set `RAMLAL_WELLFOUND_ROLE` to the role slug from a public Wellfound role URL to change the shared search. The page may require JavaScript or restrict access. Availability depends on the public content returned to the server.

To supplement Wellfound with indexed results and include indexed LinkedIn and X results, set `RAMLAL_SEARXNG_URL` to the base URL of a trusted [SearXNG](https://docs.searxng.org/) instance reachable from the backend. Enable `json` under `search.formats` and use search engines that permit your use. Set `RAMLAL_SEARCH_QUERY` to a public phrase, default `software engineer`. Each refresh issues four restricted searches covering LinkedIn jobs, Wellfound jobs, LinkedIn posts and X posts. Coverage depends on indexed results. Leave the URL blank to skip indexed search. The public Wellfound check runs independently. Existing TinyFish credentials are used only by the original CLI.

### Share LinkedIn and Wellfound results from the existing daily search

If Heroku Scheduler already runs `python main.py` daily, keep that one job at its current frequency. It still uses the configured TinyFish and Groq accounts and the original résumé. It now shares public LinkedIn and Wellfound job details with the catalog, including candidates that missed the original score cutoff. The web worker scores them separately for every onboarded account. The handoff makes no additional search or AI calls. Existing provider usage and plan limits still apply.

After deploying the backend, run this once to refresh the feeds and include saved LinkedIn and Wellfound links from the last 30 days.

```sh
heroku run --app ramlal-api --exit-code "python main.py --sync"
```

The regular sync, including `--sync`, imports recent saved links without starting a TinyFish search. Matching uses each account's own résumé and preferences. Original scores, application status and notes stay private. Only recommendations above 7.0 qualify. The CLI output and **Sync details** show how many catalog entries from each site were checked and qualified. Those counts include previously seen listings. The daily goal counts only first-time matches.

### Rebuild generated jobs on Heroku

Deploy the backend containing the rebuild command first. From an authenticated Heroku CLI, run this once to replace generated workspace jobs across all accounts.

```sh
heroku run --app ramlal-api --exit-code "python main.py --rebuild-jobs"
```

The command fetches public listings first, respecting provider cooldowns. It replaces old untracked recommendations and the shared listing cache in one PostgreSQL transaction. It checks each account against its own résumé versions, preferences and feedback. The public cache contains unscored listings for reuse by other profiles. Only screened results above the cutoff become recommendations. The final line reports how many public listings were checked, how many accounts were scored and how many matches passed. A partial outage can limit the refresh to the available sources. If no new listings arrive or scoring fails, the previous job data stays intact.

The rebuild preserves accounts, logins, résumés, settings, tracked jobs, notes, reminders, dismissals, sync logs and the separate legacy CLI tables. Older tracked jobs stay outside recommendations until a feed returns them again and they qualify. A fresh account needs a résumé and completed preferences. Use the regular sync for scheduled updates.

A sleeping web dyno cannot run the built-in timer. If you want only the shared feeds on an external schedule, schedule `python main.py --sync` and set `RAMLAL_SYNC_INTERVAL_HOURS=0`. Replacing the daily `python main.py` job with this command stops fresh searches through TinyFish.

### Optional browser MCP

Install system Chromium and run the following in the repository root.

```sh
npm install --prefix .venv/render --no-save --no-audit --no-fund @playwright/mcp@0.0.87
```

Set `PLAYWRIGHT_MCP=1` in `.env`. If Chromium is outside PATH, set `CHROMIUM_PATH` to its executable. The isolated local stdio server uses no login. Its allowed origins are `wellfound.com`, `www.linkedin.com` and `static.licdn.com`. Exercise a supported public URL with `.venv/bin/python test_fetch.py URL`.

### Legacy data and optional automation

The original single-candidate tables stay separate. After verifying the original owner's account, the database operator can explicitly import its résumé, scores and application history once.

```sh
.venv/bin/python -m lib.migrate import-legacy owner@example.com
```

The owner should then complete preferences. Only public listing fields enter the shared catalog. The workspace migrations are transactional and run on API startup. Stop the API and back up data before reverting migrations. `python -m lib.migrate down-one` reverts the latest version. `python -m lib.migrate down` removes all workspace tables including private account data and keeps the legacy tables.

The original `python main.py` workflow uses `resume.pdf` or the stored legacy PDF, `GROQ_API_KEY`, optional `GROQ_MODEL` and `TINYFISH_API_KEY` for external scoring and search. It uses `api.groq.com` and `api.search.tinyfish.ai`. The original `python apply.py` submits eligible legacy jobs via `~/.local/bin/hermes` and uses optional `CANDIDATE_*` contact fields from `.env.example`.

Web automation is opt-in for a trusted account. Set `RAMLAL_AGENT_USER_ID`, `GROQ_API_KEY` and `RAMLAL_HERMES_IMAGE` to enable it. Preinstall a local Docker image containing a noninteractive Hermes CLI on PATH, a browser and Groq model configuration. Keep personal profiles and cookies out of the image. Each invocation uses a new container. The confirmed queue includes reviewed Saved jobs with a matching PDF, supported HTTPS Lever or Greenhouse URL, auto-apply eligibility and fewer than three attempts. It rechecks status before submission. Inspect uncertain submissions on the employer site before re-saving. Manual application is available regardless of agent configuration.

## Verification

Use a local test database. The workspace tests use disposable accounts and listings. The original database runner cleans up its own fixtures.

```sh
.venv/bin/python -m lib.migrate up
.venv/bin/python -m unittest -v test_boards test_workspace test_matching test_experience test_rebuild test_tailoring test_social
.venv/bin/python test_agent_db.py
.venv/bin/python -m pip install ruff mypy
.venv/bin/ruff check --target-version py310 .
.venv/bin/mypy --ignore-missing-imports api config lib main.py apply.py migrate_excel.py
cd frontend
node --test test/jobFilters.test.js
npm run typecheck
npm run lint
npm run build
```

The initial audit and provider decisions are in [AUDIT.md](AUDIT.md).
