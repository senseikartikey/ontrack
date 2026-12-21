"""
SQLAlchemy models for /ml. `TripUpdate` is a read-side mirror of
/ingestion/models.py's table (same pattern as /backend/models.py -- see that file's
docstring for why this isn't a shared import across agent-owned directories).
`DelayBaseline` is a table /ml owns and writes to; /backend reads it.
"""
from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class WeatherHourly(Base):
    """Read-side mirror of /ingestion/models.py's WeatherHourly -- used as a
    feature source by features.py."""

    __tablename__ = "weather_hourly"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    forecast_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    temperature_f: Mapped[float] = mapped_column(Float, nullable=True)
    wind_speed_mph: Mapped[float] = mapped_column(Float, nullable=True)
    precipitation_probability_pct: Mapped[float] = mapped_column(Float, nullable=True)
    short_forecast: Mapped[str] = mapped_column(String, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ServiceAlert(Base):
    """Read-side mirror of /ingestion/models.py's ServiceAlert -- used as a
    feature source by features.py (active alert count per line)."""

    __tablename__ = "service_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alert_id: Mapped[str] = mapped_column(String)
    line: Mapped[str] = mapped_column(String, nullable=True)
    header_text: Mapped[str] = mapped_column(String)
    description_text: Mapped[str] = mapped_column(String, nullable=True)
    active_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    active_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TripUpdate(Base):
    __tablename__ = "trip_updates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trip_id: Mapped[str] = mapped_column(String)
    line: Mapped[str] = mapped_column(String)
    direction: Mapped[str] = mapped_column(String, nullable=True)
    stop_id: Mapped[str] = mapped_column(String)
    scheduled_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actual_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    delay_seconds: Mapped[int] = mapped_column(Integer, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DelayBaseline(Base):
    """
    v1 statistical baseline: average observed delay for a (line, hour_of_day,
    day_of_week) bucket. `hour_of_day` is the scheduled_time's local hour (0-23);
    `day_of_week` follows Python's convention (Monday=0 .. Sunday=6).

    Deliberately does not bucket by weather yet, even though the project plan's
    original v1 description included it -- with zero real data so far, a finer
    bucket just means sparser (and less trustworthy) sample sizes. Weather
    buckets are a reasonable fast-follow once there's enough real history that
    the finer grouping still clears MIN_SAMPLES_THRESHOLD.
    """

    __tablename__ = "delay_baseline"

    line: Mapped[str] = mapped_column(String, primary_key=True)
    hour_of_day: Mapped[int] = mapped_column(Integer, primary_key=True)
    day_of_week: Mapped[int] = mapped_column(Integer, primary_key=True)
    avg_delay_seconds: Mapped[float] = mapped_column(Float)
    sample_size: Mapped[int] = mapped_column(Integer)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackAssignment(Base):
    """Read-side mirror of /ingestion/models.py's TrackAssignment -- used as the
    history source by compute_track_predictions.py. See that table's docstring
    (ingestion/models.py) for the full station-identifier-space context and why
    `track` being NULL means "unknown," not "no track."""

    __tablename__ = "track_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    station_code: Mapped[str] = mapped_column(String)
    station_name: Mapped[str] = mapped_column(String, nullable=True)
    train_id: Mapped[str] = mapped_column(String)
    line: Mapped[str] = mapped_column(String, nullable=True)
    destination: Mapped[str] = mapped_column(String, nullable=True)
    track: Mapped[str] = mapped_column(String, nullable=True)
    scheduled_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackPrediction(Base):
    """
    Precomputed track prediction for a specific train_id at New York Penn Station,
    written by compute_track_predictions.py -- one row per train_id (not per
    station/train pair, since the only station covered is "NY" right now, but
    station_code is stored for clarity/future extension to other Amtrak-dispatched
    stations that share this same "official data has no early track visibility"
    problem).

    Methodology mirrors Clever Commute's own published approach (grouping by exact
    train number, not just line/time-of-day, and reporting occurrence count +
    historical share as an honest confidence signal rather than a guarantee) --
    see compute_track_predictions.py's module docstring for the full writeup and
    the confidence-tier thresholds in config.py.

    Only written when sample_size clears TRACK_MIN_SAMPLES_LOW (3) -- below that,
    no row is written at all, same honesty convention as DelayBaseline/MLPrediction
    skipping rather than fabricating a low-confidence guess from almost no data.
    """

    __tablename__ = "track_predictions"

    train_id: Mapped[str] = mapped_column(String, primary_key=True)
    station_code: Mapped[str] = mapped_column(String)
    predicted_track: Mapped[str] = mapped_column(String)
    confidence: Mapped[str] = mapped_column(String)  # "high" | "medium" | "low"
    sample_size: Mapped[int] = mapped_column(Integer)
    top_track_share: Mapped[float] = mapped_column(Float)
    # "train" (this train number's own past departures) or "line_time" (same line,
    # departing within +/-30 min, when the train itself has too little history).
    # Added after the table existed -- see db.py's init_db for the in-place ALTER.
    basis: Mapped[str] = mapped_column(String, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MLPrediction(Base):
    """
    v2 model predictions, precomputed per (line, hour_of_day, day_of_week) bucket --
    same bucketing convention as DelayBaseline, same reason (precomputed and cached,
    not computed per-request, so the backend never needs the model itself loaded).

    Only written by train_model.py when the model clears MIN_TRAINING_ROWS AND beats
    the current statistical baseline's MAE on a held-out test set -- see that file.
    `mae_seconds`/`baseline_mae_seconds` are stored so the backend/README can report
    the comparison honestly rather than just asserting the model is better.
    """

    __tablename__ = "ml_predictions"

    line: Mapped[str] = mapped_column(String, primary_key=True)
    hour_of_day: Mapped[int] = mapped_column(Integer, primary_key=True)
    day_of_week: Mapped[int] = mapped_column(Integer, primary_key=True)
    predicted_delay_seconds: Mapped[float] = mapped_column(Float)
    model_version: Mapped[str] = mapped_column(String)
    mae_seconds: Mapped[float] = mapped_column(Float)
    baseline_mae_seconds: Mapped[float] = mapped_column(Float)
    sample_size: Mapped[int] = mapped_column(Integer)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackSignalReading(Base):
    """Read-side mirror of /ingestion/models.py's TrackSignalReading."""

    __tablename__ = "track_signal_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    station_code: Mapped[str] = mapped_column(String)
    train_id: Mapped[str] = mapped_column(String)
    scheduled_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    circuit: Mapped[str] = mapped_column(String, nullable=True)
    signal_track: Mapped[str] = mapped_column(String, nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=True)
    longitude: Mapped[float] = mapped_column(Float, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackMethodAccuracy(Base):
    """
    How often each NY Penn track method was right over the last
    TRACK_ACCURACY_WINDOW_DAYS, scored by compute_track_predictions.py against the
    track NJ Transit eventually posted. One row per (station_code, method):
      - "signal": the live circuit reading taken before the board posted.
      - "history": the historical pick, replayed using only earlier service days.
    `departures` is every posted departure in the window, `calls` how many the
    method made a call for (coverage = calls / departures), `hits` how many of
    those calls matched. The backend shows these numbers instead of a made-up
    confidence, so a method that stops working says so.
    """

    __tablename__ = "track_method_accuracy"

    station_code: Mapped[str] = mapped_column(String, primary_key=True)
    method: Mapped[str] = mapped_column(String, primary_key=True)
    window_days: Mapped[int] = mapped_column(Integer)
    departures: Mapped[int] = mapped_column(Integer)
    calls: Mapped[int] = mapped_column(Integer)
    hits: Mapped[int] = mapped_column(Integer)
    median_lead_minutes: Mapped[float] = mapped_column(Float, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackCoordinateCodebook(Base):
    """
    Which NY Penn board-row GPS coordinate (rounded to 5 dp) means which platform
    track. Seeded from BeatTheBoard's codebook, then corrected by our own
    track_signal_readings: once a coordinate has >= TRACK_COORD_MIN_DEPARTURES of
    our departures, it is kept only at >= TRACK_COORD_MIN_PURITY agreement.
    Replaced wholesale each run by compute_track_predictions.py. /backend uses it
    to turn a live board coordinate into a "signal" track call.
    """

    __tablename__ = "track_coordinate_codebook"

    station_code: Mapped[str] = mapped_column(String, primary_key=True)
    latitude: Mapped[float] = mapped_column(Float, primary_key=True)
    longitude: Mapped[float] = mapped_column(Float, primary_key=True)
    track: Mapped[str] = mapped_column(String)
    departures: Mapped[int] = mapped_column(Integer)
    purity: Mapped[float] = mapped_column(Float)
    # "beattheboard" (seed, see data/README.md) | "ontrack" (learned). Added after
    # the table existed -- see db.py's init_db.
    source: Mapped[str] = mapped_column(String, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackCircuitCodebook(Base):
    """
    Exact signal-circuit -> NY Penn platform track lookup, seeded from
    BeatTheBoard's published codebook (with the author's permission; see
    data/README.md) and corrected by our own posted tracks, same rules as
    TrackCoordinateCodebook. Checked before the 22 - n circuit rule, so it also
    covers circuits the rule can't decode (e.g. route indications at platform 1-4).
    """

    __tablename__ = "track_circuit_codebook"

    station_code: Mapped[str] = mapped_column(String, primary_key=True)
    circuit: Mapped[str] = mapped_column(String, primary_key=True)
    track: Mapped[str] = mapped_column(String)
    observations: Mapped[int] = mapped_column(Integer)
    purity: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
