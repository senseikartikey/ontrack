# CLAUDE.md

Project context for Claude Code (and any human collaborator) working in this repo.

## What this is

**OnTrack** — fixes what NJ Transit's own app gets wrong, for every heavy-rail line in New Jersey (14 lines statewide as of 2026-08-02, not just Newark-area ones). NJ Transit's app buries its own live departure board, doesn't show transfers up front, and only tells you a train is late after you're already on the platform. OnTrack combines the features scattered across NJ Transit's app and third-party alternatives — a real live board, a transfer lookup, a trip companion view — into one place, and predicts delay risk before you leave the house instead of just reporting it after the fact. See [`docs/PRD-v2.md`](docs/PRD-v2.md) for the full research behind this positioning and [`ENGINEERING_LOG.md`](ENGINEERING_LOG.md) for the statewide-expansion/rebrand entries (2026-08-02).

**v2 direction**: on top of the public-data core above, v2 adds lightweight user accounts (email-based, via Supabase Auth) so personalization (saved lines, targeted push/email alerts) is possible — see `docs/PRD-v2.md`'s Phase 2.

Data sources stay public/documented only (GTFS-RT, static GTFS, RailData API, NWS weather). PII stays minimal by design: v2 accounts are email-only, and there is **no payment data, no ticketing, no government ID** — that would require an official NJT commercial partnership and PCI-DSS scope, explicitly out of scope for this project.

Built as a portfolio/showcase project (meetups, conferences) with a real path to becoming a small product later.

## Architecture at a glance

```
GTFS-RT + GTFS static + weather  →  /ingestion  →  Postgres (Supabase)
                                                        │
                                          /ml  (baseline + LightGBM, precomputed)
                                                        │
                                          /backend (FastAPI, reads DB + predictions)
                                                        │
                                          /frontend (Next.js: dashboard + landing page)
```

## Directory map → agent ownership

| Directory | Owning agent | What lives there |
|---|---|---|
| `/ingestion` | `data-engineer-agent` | GTFS-RT poller, static GTFS loader, weather fetcher, DB models/migrations |
| `/backend` | `backend-engineer-agent` | FastAPI app: routers, prediction-serving, caching |
| `/ml` | `ml-engineer-agent` | Feature engineering, baseline model, LightGBM training, evaluation |
| `/frontend` | `frontend-engineer-agent` | Next.js app: dashboard + landing page |
| `/infra` | `devops-engineer-agent` | GitHub Actions workflows, Render/Vercel/Supabase config |
| `docs/`, `README.md` | `docs-writer-agent` | Architecture diagrams, demo script |
| root docs (this file, `AGENTS.md`, etc.) | `pm-agent` | Kept current as the project evolves |

Full agent roles and when to invoke each one: see [`AGENTS.md`](AGENTS.md).
Reusable project workflows (deploy checks, data verification, demo prep): see [`SKILLS.md`](SKILLS.md).
Running history of what was built and what broke: see [`ENGINEERING_LOG.md`](ENGINEERING_LOG.md).

## Conventions

- **Commits**: imperative, present tense, scoped (`ingestion: add GTFS-RT poller`, `frontend: build hero section`). One logical change per commit.
- **Directories stay owned**: work inside `/ingestion` goes through `data-engineer-agent`, etc. Don't let one agent freelance in another's directory — if a change spans two, do it as two coordinated invocations.
- **No secrets committed**: NJ Transit API keys, weather API keys, and DB connection strings live in `.env` (gitignored) locally and in the hosting provider's secret manager in deployment. `.env.example` documents required vars.
- **Every meaningful unit of work gets an `ENGINEERING_LOG.md` entry** — especially anything that broke and got fixed. This is the project's memory across sessions.

## How to run locally

- `/ingestion`: see `/ingestion/README.md`.
- `/backend`: see `/backend/README.md`.
- `/ml`: see `/ml/README.md`.
- `/frontend`: see `/frontend/README.md`.
- Scheduled jobs (production): see `/infra/README.md`.

## Current status

**Live and deployed (as of 2026-12-21).** Frontend: https://ontrack-rail.vercel.app (Vercel). API: https://ontrack-api-ffei.onrender.com (Render, Virginia, next to Supabase us-east-1). Repo: [github.com/senseikartikey/ontrack](https://github.com/senseikartikey/ontrack).

- **Ingestion**: every 5 min. GitHub's cron is throttled, so cron-job.org fires `ingest.yml` via `workflow_dispatch`; see `infra/README.md`. The NJT token is cached in the DB (10 `getToken`/day limit).
- **ML (daily)**: the delay baseline is served. The LightGBM model retrains daily but currently loses to the baseline, so it writes nothing. NY Penn track predictions: history picks, circuit/coordinate codebooks (seeded from a third-party codebook used with permission, corrected by our own data), and measured accuracy per method.
- **Backend**: read-only, with a response cache; `/lines/{line}/summary` serves the dashboard in one call; `/stations/{code}/predicted-tracks` returns posted → live signal → history calls.
- **Frontend**: `/`, `/dashboard` and `/board` are server-prerendered with live data; `/ny-penn` shows track calls with measured hit rates.
- **CI**: `.github/workflows/ci.yml` runs backend pytest (Postgres service), frontend lint/typecheck/tests/build, and ingestion + ml unit tests.

**What's next**:
- A faster NY Penn poller (seconds, not 5 min) for earlier and wider live-signal coverage.
- Delay model: keep retraining; it is served automatically once it beats the baseline.
- `docs/PRD-v2.md` Phase 2 ("Personalize": accounts, saved lines, alerts).

See `ENGINEERING_LOG.md` for full details and the plan file for the 4-6 week build sequence.
