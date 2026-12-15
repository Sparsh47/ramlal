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

Each score uses the best of the account’s résumé versions. The local scorer weighs recognized skills, role and description overlap and stated preferences. It caps matches with explicit dealbreakers. Dismissal reasons adjust subsequent scoring for that account. Restoring a job removes its signal. Feedback about pay uses comparable ranges. Gaps describe missing résumé evidence. Tailoring ranks existing résumé lines against the role and rewrites them conservatively. Sparse résumés may yield fewer than two suggestions. Flags for age, reposts, experience, citizenship and time zones are cues for review.

## Sync and integrations

FastAPI runs the durable queue and checks for daily work once a minute. Set `RAMLAL_SYNC_INTERVAL_HOURS` to 1–8760 hours, default 24, or 0 to disable scheduling. Use **Sync jobs** or run `.venv/bin/python main.py --sync` to explicitly refresh the shared catalog and score all onboarded accounts from the CLI. Normal sync reuses each source for an hour. Feed workers use independent leases, bounded retries, provider cooldowns and an eight-second batch deadline. Previously ingested listings survive a failed fetch. Server-sent events deliver per-account progress. The inbox holds new results for an explicit click.

| Integration | Choice and fallback |
| --- | --- |
| Remote OK, Arbeitnow, GitLab Greenhouse, Simplify | Direct public JSON avoids browser rendering and API keys. Allow `remoteok.com`, `www.arbeitnow.com`, `boards-api.greenhouse.io` and `raw.githubusercontent.com`. Each feed can succeed independently. Simplify contributes up to 100 recent active new-grad listings with limited metadata. |
| PostgreSQL, PyMuPDF, scoring and tailoring | Local queries and computation keep private data off third-party servers during normal use. |
| Lever and Greenhouse job detail | The original discovery CLI prefers native structured descriptions from `api.lever.co` and `boards-api.greenhouse.io`. It keeps the search snippet if content is unavailable. |
| Wellfound and LinkedIn | Optional local Playwright MCP handles client-rendered descriptions in the original discovery workflow. Wellfound tries rendering first, then direct extraction. LinkedIn prefers static extraction. If a provider blocks requests or rate-limits the renderer, the original search snippet remains available. |

Canonical URLs and matching company, title, location and sufficiently detailed normalized content identify syndicated jobs. Distinct requisitions with similar short descriptions stay separate. A publication date advancing by at least seven days from the same provider can count as a repost. The UI flags listings at 30 days or two reposts.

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
.venv/bin/python -m unittest -v test_workspace test_matching test_tailoring
.venv/bin/python test_agent_db.py
.venv/bin/python -m pip install ruff mypy
.venv/bin/ruff check --target-version py310 .
.venv/bin/mypy --ignore-missing-imports api config lib main.py apply.py migrate_excel.py
cd frontend
npm run typecheck
npm run lint
npm run build
```

The initial audit and provider decisions are in [AUDIT.md](AUDIT.md).
