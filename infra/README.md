# /infra

Owned by `devops-engineer-agent`. Scheduled ingestion/compute workflows live in `/.github/workflows/` (GitHub Actions requires them at the repo root, not inside `/infra` itself — this file documents them).

## Workflows
- **`ingest.yml`** — every 5 minutes (via the external trigger below; GitHub's own schedule is only a fallback): `poll_weather.py`, `poll_gtfs_rt.py`, `poll_alerts.py`, `poll_track_assignments.py`. The first three verified working against the real APIs as of 2026-08-01; `poll_track_assignments.py` added 2026-08-02, verified against the real NJT RailData `getTrainSchedule` endpoint — see `ENGINEERING_LOG.md`. All four share the same NJT-authenticated (or weather-only) credentials and quota, see the note below.
- **`static-gtfs.yml`** — weekly: `static_gtfs_loader.py` (the static feed changes rarely).
- **`baseline.yml`** — daily: `compute_baseline.py`, `train_model.py` (skips itself if there isn't enough data yet), `compute_track_predictions.py` (added 2026-08-02 — recomputes NY Penn track-prediction confidence from `track_assignments` history; the delay distribution and track-usage patterns both shift slowly, so daily is plenty for all three).

## NJT auth quota
`poll_gtfs_rt.py`, `poll_alerts.py`, and `poll_track_assignments.py` all authenticate against NJT RailData with the same `NJT_USERNAME`/`NJT_PASSWORD` secrets. NJT's account has a hard 10-per-day token-issuance quota, discovered 2026-08-02 — a `data-engineer-agent` token-refresh/caching fix in `ingestion/njt_client.py` is what actually manages that constraint (not a workflow-schedule concern); see `ENGINEERING_LOG.md` for the current state of that fix.

## Why 5 minutes, not 60-120s
The project plan describes 60-120s polling as ideal for a dedicated worker. GitHub Actions' cron has no finer granularity than a minute, and scheduled runs aren't guaranteed to fire exactly on time besides. 5 minutes is the practical floor for this free-tier approach.

## External trigger for `ingest.yml` (GitHub's schedule alone is not enough)
GitHub throttles `schedule:` runs far below what the cron asks for: in December 2026 the `*/5` schedule actually fired every 3-12 hours (about 5 runs a day instead of 288), so the live board, departures and data-confidence indicator were empty most of the day and the delay history the baseline and model learn from stayed thin. `workflow_dispatch` runs are not throttled the same way, so an external scheduler fires the workflow every 5 minutes through the GitHub API; the `schedule:` entry stays as a fallback. The workflow's `concurrency: ingest` group keeps a slow run and a new trigger from overlapping.

Setup (one-time):
1. Create a **fine-grained personal access token** limited to this repository only, with **Actions: Read and write** and nothing else.
2. In the scheduler (e.g. cron-job.org), add a job every 5 minutes: `POST https://api.github.com/repos/senseikartikey/ontrack/actions/workflows/ingest.yml/dispatches`, headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, body `{"ref":"master"}`. GitHub answers `204` on success.
3. Check `gh run list -w ingest.yml` shows `workflow_dispatch` runs about every 5 minutes.

Only token issuance is capped by NJT (10/day, handled by the DB token cache below), not data calls, so 288 runs a day is within quota. Each run takes about 30 s, and Actions minutes are unlimited while the repo is public.

## Keeping the free backend awake
Render's free web services sleep after about 15 idle minutes, and the next request then waits 30-60 s for a cold start. The same external scheduler that triggers `ingest.yml` sends `GET https://ontrack-api-ffei.onrender.com/health` every 10 minutes. One always-on free service fits inside Render's monthly free instance hours.

## Required GitHub repo secrets
Set these under Settings → Secrets and variables → Actions:
- `DATABASE_URL` — the Supabase Postgres connection string (same one used locally).
- `NJT_USERNAME` / `NJT_PASSWORD` — from the NJ Transit developer portal, once registered.
- `WEATHER_USER_AGENT` — a descriptive string per NWS API policy (e.g. `"OnTrack (contact: you@example.com)"`).

## Keep this repo public
GitHub Actions minutes are unlimited for public repos and capped at 2000 min/month for private ones. At a 5-minute ingestion cadence, a private repo would exhaust that quota in days. Since this is a portfolio project anyway, keep it public rather than reducing polling frequency to fit a private-repo budget.

## Deployment

Per the project plan: Supabase (Postgres, already set up — see the DB connection this repo already uses locally and in GitHub Actions secrets), Render (backend), Vercel (frontend, configured separately by whichever pass owns `/frontend` — see that layer's own config/README, not this file). This section covers the backend/Render half only.

### Backend on Render — `infra/render.yaml`

`infra/render.yaml` is a [Render Blueprint](https://render.com/docs/infrastructure-as-code) that defines a single free-tier web service (`ontrack-api`) for the FastAPI app in `/backend`:
- **Runtime**: native Python (`runtime: python`) — no Dockerfile. `backend/requirements.txt` has no system-level dependencies, so there was no concrete reason to introduce one.
- **Root directory**: `backend` (`rootDir: backend` in the Blueprint) — build/start commands run from inside `/backend`, matching how it's run locally (`uvicorn main:app`, per `backend/README.md`).
- **Build command**: `pip install -r requirements.txt`.
- **Start command**: `uvicorn main:app --host 0.0.0.0 --port $PORT` — `$PORT` is injected by Render; `--host 0.0.0.0` is required for Render's health checker and public router to reach the process (binding to `127.0.0.1`, uvicorn's default, would not be reachable).
- **Health check**: `/health` (already implemented in `backend/main.py`, returns `{"status": "ok"}`).
- **Plan**: `free`.

### Environment variables — entered manually in the Render dashboard, not in this repo

The Blueprint declares two env vars with `sync: false`, which tells Render to prompt for a value in the dashboard during Blueprint creation rather than accepting (or storing) a value from `render.yaml` itself. Neither is committed anywhere in this repo:

- **`DATABASE_URL`** — the same Supabase Postgres connection string already used by `/backend/.env` locally and by this repo's GitHub Actions secrets (see "Required GitHub repo secrets" above). Consumed by `backend/config.py`: `DATABASE_URL = os.environ.get("DATABASE_URL", "")`.
- **`CORS_ORIGINS`** — a comma-separated list of allowed frontend origins, split in `backend/config.py`: `[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()]`.

**Chicken-and-egg note on `CORS_ORIGINS`**: the backend needs to deploy before the Vercel frontend has a real URL to put in this list, and Vercel deploys are easiest to verify against a live backend URL. Break the cycle by deploying the backend first with a placeholder value (e.g. `http://localhost:3000`, or the Render service's own URL as a harmless placeholder) so the API is reachable, then once the frontend's real Vercel URL exists, go back into the Render dashboard (service → Environment) and update `CORS_ORIGINS` to that real URL, which triggers an automatic redeploy. No code or Blueprint change is needed for that follow-up update — it's a dashboard-only edit.

### Creating the Blueprint instance (manual, one-time, in the Render dashboard)

This repo only prepares the config — nobody has deployed this yet. To actually deploy:
1. In the Render dashboard, click **New** → **Blueprint**.
2. Connect (or select, if already connected) the `ontrack` GitHub repo.
3. When prompted for the Blueprint file path, enter `infra/render.yaml` — Render's auto-detection only looks at the repo root by default, and this file intentionally lives in `/infra` per this repo's directory-ownership convention, so this step must be done explicitly.
4. Render will parse the file and show one service to create (`ontrack-api`). Confirm the plan (free) is what you expect.
5. When prompted, fill in `DATABASE_URL` and `CORS_ORIGINS` with real values (see above) — these fields exist because of `sync: false`, and Render will not let the Blueprint apply without some value entered.
6. Click **Apply** / **Create Blueprint**. Render will build and deploy; watch the build logs for the `pip install` step and then the deploy logs for uvicorn starting.
7. Once live, verify `https://<your-service>.onrender.com/health` returns `{"status": "ok"}` before wiring the frontend to it — per this project's convention, run (or have `qa-engineer-agent`/the `deploy-check` skill run) a sanity check against the deployed URL rather than assuming success from a green build.
8. Come back and update `CORS_ORIGINS` once the Vercel frontend URL is known (see the chicken-and-egg note above).

Note: Render's free web services spin down after a period of inactivity and take a few seconds to wake on the next request — expected and acceptable for a portfolio project, not a bug.
