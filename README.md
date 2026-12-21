# OnTrack

A rider-first live board and delay-risk tool for every NJ Transit heavy-rail line (14 lines statewide), plus early track calls at New York Penn Station. Built entirely on public data: NJ Transit's RailData API, public static GTFS, and NWS weather. No accounts, no PII.

**Live**: [ontrack-rail.vercel.app](https://ontrack-rail.vercel.app) · API: [ontrack-api-ffei.onrender.com](https://ontrack-api-ffei.onrender.com/docs)

## What it does
- **Live board** (`/board`): DepartureVision-style departures for any station with live traffic, with each train's current delay and the posted track at the multi-track stations OnTrack polls. It refreshes every 30 s and is prerendered on the server, so the page arrives with data in it.
- **NY Penn tracks** (`/ny-penn`): a track for each NJ Transit and Amtrak departure from New York Penn before NJ Transit posts it, labelled by how it was obtained:
  - **posted**: NJ Transit's board shows it (official).
  - **live signal**: read from NJ Transit's live data before the board posts it. Either the signal circuit the train set is standing on (`getVehicleData`'s `ICS_TRACK_CKT`) or the fixed per-track GPS coordinate NJ Transit puts on the board row early. Usually 20–30 minutes ahead of the board.
  - **usual track**: a guess from this train's, or its line's, recent history. Marked `*` and much weaker (about 15% right at NY Penn).

  The page shows each method's hit rate, measured daily against the tracks NJ Transit actually posted.
- **Line dashboard** (`/dashboard`): per line, the live status, predicted delay risk, a rolling 7/30-day on-time scorecard, service alerts, and a data-confidence badge that flags when NJ Transit's own feed looks unreliable. Everything loads in one request.
- **Transfers** (`/hub`): for any station, which lines call there and each one's next scheduled departures.
- **On this train** (`/trips/[tripId]`): a live trip's remaining stops with estimated arrivals.
- **Honest empty states**: if the feed is behind or a sample is too small, the page says so ("feed last updated 2 h ago", "not enough data yet") rather than showing a made-up number.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        NJT["NJ Transit RailData API<br/>(vehicles, boards, alerts)"]
        GTFS["NJ Transit static GTFS"]
        NWS["NWS Weather API"]
    end

    subgraph Ingestion["ingestion: every 5 min (GitHub Actions)"]
        POLL["poll_gtfs_rt · poll_alerts · poll_weather<br/>poll_track_assignments (+ NY Penn signal readings)"]
        STATIC["static_gtfs_loader (weekly)"]
    end

    DB[("Postgres<br/>(Supabase, us-east-1)")]

    subgraph ML["ml: daily"]
        BASE["compute_baseline · train_model (LightGBM)"]
        TRACKS["compute_track_predictions<br/>(history + codebooks + accuracy)"]
    end

    subgraph Backend["backend: FastAPI on Render (Virginia)"]
        API["lines · live · predict · summary<br/>stations · board · predicted-tracks<br/>trips · alerts · response cache"]
    end

    subgraph Frontend["frontend: Next.js on Vercel"]
        PAGES["landing · dashboard · board<br/>hub · trips · ny-penn"]
    end

    NJT --> POLL
    NWS --> POLL
    GTFS --> STATIC
    POLL --> DB
    STATIC --> DB
    DB --> BASE --> DB
    DB --> TRACKS --> DB
    DB --> API --> PAGES
```

- **Ingestion** runs every 5 minutes. GitHub's own cron is throttled to every few hours, so an external scheduler fires the workflow; see [`infra/README.md`](infra/README.md).
- **NJ Transit token:** NJ Transit allows only 10 `getToken` calls a day, so one token is cached in the database and shared by every job.
- **Backend:** read-only (`AUTOCOMMIT`), with an in-process response cache. TTLs range from 30 s for live data to 1 h for static data.

## Project structure
```
/ingestion   → NJ Transit + weather pollers, static GTFS loader, DB models
/ml          → delay baseline, LightGBM model, NY Penn track predictions
/backend     → FastAPI app (read-only) + tests
/frontend    → Next.js app (landing page, dashboard, board, hub, trips, NY Penn)
/infra       → Render/Vercel config, scheduling notes
/.github     → ingest, daily ML, weekly static GTFS, CI workflows
```

See [`ENGINEERING_LOG.md`](ENGINEERING_LOG.md) for a dated history of what was built, what broke and why, [`CLAUDE.md`](CLAUDE.md) for project context, and [`AGENTS.md`](AGENTS.md) for directory ownership.

## Setup
Each layer has its own README with exact steps:
- [`/ingestion/README.md`](ingestion/README.md)
- [`/backend/README.md`](backend/README.md)
- [`/ml/README.md`](ml/README.md)
- [`/frontend/README.md`](frontend/README.md)
- [`/infra/README.md`](infra/README.md): scheduled jobs, external trigger, required secrets

## Tests and CI
[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request:
- **backend:** pytest against a Postgres 16 service container.
- **frontend:** lint, typecheck, unit tests (`node --test`), and a production build.
- **ingestion and ml:** a syntax check plus their unit tests (circuit decoding, track history, codebooks, accuracy scoring).

## Credits
The NY Penn signal-circuit rule (`platform = 22 - n`) was published by [dknowles2/ha-njtransit](https://github.com/dknowles2/ha-njtransit) (Apache-2.0). The NY Penn coordinate and circuit codebook comes from [jkatdare/BeatTheBoard](https://github.com/jkatdare/BeatTheBoard), used with the author's permission. See [`ml/data/README.md`](ml/data/README.md).

## What's next
- **Faster NY Penn polling:** an always-on poller (seconds instead of 5 minutes) would make live-signal calls earlier and cover more trains.
- **Delay model:** the LightGBM model currently loses to the statistical baseline on real data, so `/predict` serves the baseline. It retrains daily and takes over automatically once it wins.
- **Phase 2 of [`docs/PRD-v2.md`](docs/PRD-v2.md):** accounts, saved lines and targeted alerts.
