# /ml

Owned by `ml-engineer-agent`. Computes predicted delay risk for in-scope rail lines.

## Status
- **v1 statistical baseline** (`compute_baseline.py`): average observed delay per (line, hour-of-day, day-of-week) bucket, written to `delay_baseline`. Verified against both synthetic data and real production data.
- **v2 LightGBM model** (`train_model.py`, `features.py`): trains daily on real data, using a time-based split. It currently loses to the baseline (MAE 307 s vs 263 s on ~32k rows), so it writes nothing and clears any old `ml_predictions`, and `/predict` serves the baseline. It takes over automatically on the first day it wins.
- **Serving**: the backend's `/predict` prefers a `ml_predictions` row over `delay_baseline` when both exist for a bucket — see `backend/routers/lines.py`. Since `train_model.py` only ever writes a bucket after the model has beaten the baseline on a held-out test set, "a row exists" already implies "it's worth preferring."
- **NY Penn track predictions** (`compute_track_predictions.py`, daily): three things, all for New York Penn Station.
  1. **History picks** (`track_predictions`): a usual track for every train with any relevant history over the last 60 days. Each past *departure* counts once, however many times it was polled. The fallback order is the train's own ≥3 departures, then its line ±30 min (≥10), then its own 1-2 departures, a thinner line/time bucket (≥3), and finally the line at any time (≥5). Everything past the first level is rated "low", and the `basis` column says which level was used. Replaced wholesale each run.
  2. **Codebooks** for live-signal calls: `track_circuit_codebook` (signal circuit → track) and `track_coordinate_codebook` (board GPS coordinate, 5 dp → track). Both are seeded from [`data/beattheboard_codebook.json`](data/README.md) and then corrected by our own data: once a key has ≥5 of our departures, it is kept only at ≥95% agreement with the posted track, otherwise dropped.
  3. **Measured accuracy** (`track_method_accuracy`): over the last 14 days, each method is scored against the track NJ Transit posted. History is replayed using only earlier service days; a signal call is the last reading before the board posted. The backend and `/ny-penn` show these numbers instead of an invented confidence.

  Independent measurements (and ours: 15%) put history alone at about 9-16% right at NY Penn; the live signal is what makes calls accurate. Pure logic is unit-tested in `tests/`.

## Design notes
- `MIN_TRAINING_ROWS` (`config.py`, currently 500) gates `train_model.py` the same way `MIN_SAMPLES_THRESHOLD` gates the baseline — an explicit, logged skip rather than silently training (and potentially serving) a model fit on too little data. Not tuned against real data yet; revisit once there's real volume to reason about.
- `MIN_SAMPLES_THRESHOLD` (currently 20) gates the v1 baseline the same way.
- Feature set (`features.py`): line, direction, scheduled hour, day-of-week, temperature/wind/precipitation (nearest-hour join to `weather_hourly`), active alert count for the line, and a same-line "recent average delay" feature (mean delay of other same-line trips in the preceding 60 minutes — an "is this line running behind right now" signal, computed with an explicit scan rather than a pandas time-rolling window so it's easy to verify there's no leakage from a row into its own feature).
- Train/test split is **time-based** (last 20% by `scheduled_time`), never random — a trip's repeated GTFS-RT readings are correlated, so a random split would leak information between train and test.
- The v1 baseline deliberately does **not** bucket by weather — a finer bucket means sparser samples, which matters more when data is scarce. The v2 model uses weather as a continuous feature instead, which doesn't have this sparsity problem.
- Bucketing uses Python's `datetime.weekday()` convention (Monday=0..Sunday=6) throughout — both here and in the backend's `/predict` endpoint — deliberately avoiding Postgres's `EXTRACT(DOW)` (which is Sunday=0) to keep the write side and read side trivially consistent.

## Setup
```
python -m venv .venv
.venv/Scripts/activate      # .venv/bin/activate on Mac/Linux
pip install -r requirements.txt
cp .env.example .env         # same DATABASE_URL as /ingestion and /backend
```

## Running
```
python compute_baseline.py
python train_model.py
python compute_track_predictions.py
```
All three are safe to run repeatedly and run daily via [`/.github/workflows/baseline.yml`](../.github/workflows/baseline.yml).

## Tests
```
pip install -r ../ingestion/requirements.txt pytest
python -m pytest -q tests
```
No database needed; CI runs them on every push.
