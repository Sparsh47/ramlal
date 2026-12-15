# Phase 0 audit

At revision `1cb991b` the Vite/React frontend used a FastAPI service with a single shared PostgreSQL database. The daily command, upload task and Hermes runner all acted on the same candidate. The README still described an Excel-only workflow. The project uses JavaScript, with no TypeScript project or CI runner configured.

- The frontend treated a queued 202 as a finished upload and emptied the feed. Polling through completion, cancelling obsolete requests and surfacing errors fixed this. The date picker and React CSS variables were checked with TypeScript's JavaScript checker.
- Invalid dates raised 500s, end-of-day filtering missed fractional seconds, and application flags diverged from stages. Fixed input validation, status updates and concurrent run admission. Replaced per-row reads during rescoring with batched writes and a single reload.
- Duplicate inserts raced across workers, schema startup overlapped and the tests used obsolete New eligibility fixtures. Serialized migration startup, added conflict handling and locked state transitions. The agent only takes reviewed Saved jobs with fewer than three attempts.
- Canonicalized board links and validated scrape and scoring payloads. Limited cache lifetime, kept partial results when sources failed, stopped diagnostics from calling providers on import and deferred Groq initialization. Agent failures were counted as successes and example details could enter applications. Corrected outcome handling and removed assumed personal details.

## Integration decisions

Keep PostgreSQL, local PDF extraction, local scoring and structured job-board JSON direct. They already support efficient batch operations. Use optional local Playwright MCP for rendered descriptions where static extraction fails. Retain snippets on rate limits or browser failure. Prefer open job feeds over requiring a search account. Keep existing Groq and TinyFish clients optional for the original CLI. Keep Hermes submission explicit because discovery should never submit applications. No live application was submitted during verification.
