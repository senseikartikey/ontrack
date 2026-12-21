# /ingestion

Owned by `data-engineer-agent`. Collects NJ Transit rail data (statewide), service alerts, track assignments and weather into Postgres.

## Status — everything is live
- **Weather (`weather_client.py`, `poll_weather.py`)**: working, verified live against `api.weather.gov`. No API key needed.
- **Static GTFS (`static_gtfs_loader.py`)**: working, verified live against NJ Transit's public `rail_data.zip` (no auth required). Loads `routes`/`stops`/`trips`/`stop_times` reference tables -- `trips`/`stop_times` give each trip's ordered stop sequence (needed for the "on this train" companion view and the Newark-hub transfer view, see `docs/PRD-v2.md`). `stop_times` is ~46k rows on the real feed, upserted in batches of 1000 rows per `session.execute()` call (row-at-a-time was impractically slow against the remote Supabase connection at that volume; routes/stops/trips stay row-at-a-time since they're small).
- **NJ Transit RailData / GTFS-RT (`njt_client.py`, `poll_gtfs_rt.py`)**: working, verified live 2026-08-01 against the real API (RailData access approved). Real train delay data flows into `trip_updates` for all in-scope lines statewide. See `njt_client.py`'s docstring for the confirmed request/response shapes, and `config.py`'s `TRAIN_LINE_TO_CODE` for how the live feed's full line names (e.g. `"Northeast Corridor Line"`) map to our route codes.
- **Service alerts (`poll_alerts.py`)**: working, verified live 2026-08-01 against the real `getStationMSG` endpoint. Real alerts (cancellations, delays) flow into `service_alerts`, filtered to in-scope lines via `config.match_line_scope` (handles the feed's inconsistent `MSG_LINE_SCOPE` casing/formatting, e.g. `"*MontClair-Boonton Line"`).
- **Feed anomaly reconciliation (`reconcile_anomalies.py`)**: runs inside every `poll_gtfs_rt.py` invocation (before that poll's own `trip_updates` insert) and writes to a new additive `feed_anomalies` table. Detects two known NJ Transit live-feed unreliability patterns (see `docs/PRD-v2.md`'s data-confidence-indicator research): `vanished_mid_route` (a trip whose own next-stop ETA hadn't passed yet simply disappears from the feed on the next poll, with no plausible explanation like route completion) and `stale_timestamp` (a trip's `scheduled_time`/`actual_time`/`delay_seconds` stay byte-identical across 3+ consecutive polls despite `collected_at` advancing, suggesting a cached rather than fresh reading). See the module docstring for the full detection logic and its one known limitation (no ground truth for a trip's actual terminus, since GTFS-RT's `NEXT_STOP` and static GTFS's `trip_id` don't share a key -- see the "Known limitation" section below). Verified against real production `trip_updates` history (a genuine `vanished_mid_route` case was caught retrospectively) plus synthetic edge cases for `stale_timestamp` and the negative "normal completion" case -- see `ENGINEERING_LOG.md` for exactly what was verified against real vs. synthetic data.
- **Track assignments (`poll_track_assignments.py`)**: every 5 minutes, logs NJT's `getTrainSchedule` board for the stations in `TRACK_ASSIGNMENT_STATIONS` (`config.py`) as a time series in `track_assignments`. A new row is written only when a departure's track changes, or as a 30-minute checkpoint. For **New York Penn** (`"NY"`) it also writes `track_signal_readings` for every unposted departure due in the next 90 minutes that carries an early signal. That signal is the board row's `GPSLATITUDE`/`GPSLONGITUDE` (a fixed per-track coordinate NJT fills in before `TRACK`), and/or the train's live `ICS_TRACK_CKT` from `getVehicleData`, decoded by `penn_circuits.py` (`platform = 22 - n` at Penn's A and JO interlockings). Raw circuits and coordinates are kept even when they don't decode, so `/ml` can learn and re-check them.
- **NJT RailData daily quota (all NJT-authenticated scripts above)**: NJT enforces a low account-wide daily quota on `getToken` issuance -- discovered live 2026-08-02 via a real `{"errorMessage":"Daily usage limit:10. Your current daily usage: 11"}` response. `njt_client.py` now persists issued tokens to a new `njt_token_cache` table (on by default) so every poller process shares one token (assumed 6-hour TTL, `TOKEN_ASSUMED_TTL_SECONDS`) instead of each 5-minute run minting its own. See ENGINEERING_LOG.md for the root-cause writeup.

## Setup
```
python -m venv .venv
.venv/Scripts/activate      # .venv/bin/activate on Mac/Linux
pip install -r requirements.txt
cp .env.example .env         # then fill in DATABASE_URL, NJT_USERNAME, NJT_PASSWORD
```

Note (Windows): `zoneinfo` needs the `tzdata` package on Windows since it doesn't ship IANA timezone data — already in `requirements.txt`. Linux (including GitHub Actions runners) usually has system tzdata already, but the package is harmless there too.

## Running locally
```
python poll_weather.py
python static_gtfs_loader.py
python poll_gtfs_rt.py
python poll_alerts.py
python poll_track_assignments.py
```
All of them run in production every 5 minutes (static GTFS weekly).

## Tests
```
pip install -r requirements.txt pytest
python -m pytest -q tests
```
Pure unit tests (circuit decoding, signal-reading selection), no database needed; CI runs them on every push.

## Known limitation
`NEXT_STOP` in the live vehicle-data feed is a human-readable station name (e.g. `"Ridgewood"`), not the numeric `stop_id` static GTFS uses (e.g. `"107"`) — the two ID systems don't share a key, and there's no name-matching layer built yet. We store the station name as-is in the `stop_id` column; it's more immediately readable than an opaque ID would be, but it means `trip_updates.stop_id` isn't currently joinable against `stops.stop_id`. Worth revisiting if a feature needs that join (e.g. a map view).

## Scheduling
In production these run on a schedule via GitHub Actions workflows (owned by `devops-engineer-agent`, in `/.github/workflows/`, documented in `/infra/README.md`), not a long-lived worker — see `AGENTS.md` for why (free-tier worker sleep limits).
