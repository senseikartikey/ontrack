"""
Entrypoint: recompute New York Penn Station track predictions and score how
accurate each track method has really been. Runs daily (baseline.yml).

Two methods exist, and this module is honest about which one actually works:

1. "signal" -- the live one, and the accurate one. /ingestion's
   poll_track_assignments.py records each unposted departure's signal track
   circuit from getVehicleData and decodes it to a platform (penn_circuits.py).
   That reading is made at request time by the backend, not here; this module
   only scores it: for every posted departure in the last
   TRACK_ACCURACY_WINDOW_DAYS, the last decoded reading taken *before* the board
   posted is compared to the posted track. Third-party tools using this signal
   publish ~98% accuracy at a median ~28 min before departure (BeatTheBoard).

2. "history" -- the fallback for trains not yet on a platform circuit. Grouped
   per exact train number, Clever Commute style, over the last
   TRACK_HISTORY_DAYS, counting one vote per past *departure* (the previous
   version counted every poll row, so one trip observed four times looked like
   four). A train with fewer than TRACK_MIN_SAMPLES_LOW departures of its own
   falls back to its line's habits at that time of day (+/-
   TRACK_LINE_TIME_WINDOW_MINUTES), capped at "low" confidence. Independent
   measurements put per-train history at only ~9-16% right at NY Penn, so its
   own replayed accuracy is published next to it rather than implied.

Writes:
  - track_predictions: replaced wholesale per station each run, so a train that
    no longer qualifies loses its row instead of serving a months-old pick.
  - track_method_accuracy: one row per (station, method).
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from config import (
    NY_PENN_STATION_CODE,
    TRACK_ACCURACY_WINDOW_DAYS,
    TRACK_COORD_MIN_DEPARTURES,
    TRACK_COORD_MIN_PURITY,
    TRACK_HISTORY_DAYS,
    TRACK_LINE_MIN_DEPARTURES,
    TRACK_LINE_TIME_MIN_DEPARTURES,
    TRACK_LINE_TIME_MIN_THIN,
    TRACK_LINE_TIME_WINDOW_MINUTES,
    TRACK_MIN_SAMPLES_HIGH,
    TRACK_MIN_SAMPLES_LOW,
    TRACK_MIN_SAMPLES_MEDIUM,
    TRACK_SHARE_HIGH,
    TRACK_SHARE_MEDIUM,
)
from db import get_session, init_db
from models import (
    TrackAssignment,
    TrackCoordinateCodebook,
    TrackMethodAccuracy,
    TrackPrediction,
    TrackSignalReading,
)

_ET = ZoneInfo("America/New_York")
# A replayed history call may only use departures from earlier service days.
_REPLAY_GAP = timedelta(hours=12)


@dataclass
class Departure:
    train_id: str
    scheduled_time: datetime
    line: str | None
    track: str | None  # the posted track (latest non-null observation), if any
    first_posted_at: datetime | None

    @property
    def minute_of_day(self) -> int:
        local = self.scheduled_time.astimezone(_ET)
        return local.hour * 60 + local.minute


@dataclass
class HistoryCall:
    track: str
    share: float
    sample_size: int
    basis: str  # "train" | "line_time" | "line"


def collapse_departures(rows) -> list[Departure]:
    """One Departure per (train_id, scheduled_time) from time-series rows of
    (train_id, scheduled_time, line, track, observed_at)."""
    by_key: dict[tuple[str, datetime], Departure] = {}
    for train_id, scheduled_time, line, track, observed_at in sorted(rows, key=lambda r: r[4]):
        key = (train_id, scheduled_time)
        dep = by_key.get(key)
        if dep is None:
            dep = by_key[key] = Departure(train_id, scheduled_time, line, None, None)
        dep.line = line or dep.line
        track = (track or "").strip() or None
        if track:
            dep.track = track  # latest posted value wins (a re-track replaces it)
            if dep.first_posted_at is None:
                dep.first_posted_at = observed_at
    return list(by_key.values())


def _circular_minutes(a: int, b: int) -> int:
    diff = abs(a - b) % 1440
    return min(diff, 1440 - diff)


def _confidence_tier(sample_size: int, top_track_share: float, basis: str) -> str:
    if basis != "train" or sample_size < TRACK_MIN_SAMPLES_LOW:
        return "low"
    if sample_size >= TRACK_MIN_SAMPLES_HIGH and top_track_share >= TRACK_SHARE_HIGH:
        return "high"
    if sample_size >= TRACK_MIN_SAMPLES_MEDIUM and top_track_share >= TRACK_SHARE_MEDIUM:
        return "medium"
    return "low"


class HistoryModel:
    """Posted departures indexed for per-train and line/time-of-day lookups."""

    def __init__(self, posted: list[Departure]):
        self._by_train: dict[str, list[Departure]] = defaultdict(list)
        self._by_line: dict[str, list[Departure]] = defaultdict(list)
        for d in sorted(posted, key=lambda d: d.scheduled_time):
            self._by_train[d.train_id].append(d)
            if d.line:
                self._by_line[d.line].append(d)
        self._line_times = {
            line: [d.scheduled_time for d in deps] for line, deps in self._by_line.items()
        }

    def predict(
        self, train_id: str, line: str | None, minute_of_day: int, before: datetime | None = None
    ) -> HistoryCall | None:
        """Most specific history that has enough departures, in this order:
        the train itself (>= TRACK_MIN_SAMPLES_LOW), its line around this time
        (>= TRACK_LINE_TIME_MIN_DEPARTURES), then the thin versions -- the train's
        own 1-2 departures, a thinner line/time bucket, the line at any time.
        Everything past the first level is rated "low" by _confidence_tier."""
        own = self._by_train.get(train_id, [])
        line_deps: list[Departure] = self._by_line.get(line, []) if line else []
        if before is not None:
            own = [d for d in own if d.scheduled_time < before]
            if line_deps:
                line_deps = line_deps[: bisect_left(self._line_times[line], before)]
        near = [
            d
            for d in line_deps
            if _circular_minutes(d.minute_of_day, minute_of_day) <= TRACK_LINE_TIME_WINDOW_MINUTES
        ]

        if len(own) >= TRACK_MIN_SAMPLES_LOW:
            return self._call(own, "train")
        if len(near) >= TRACK_LINE_TIME_MIN_DEPARTURES:
            return self._call(near, "line_time")
        if own:
            return self._call(own, "train")
        if len(near) >= TRACK_LINE_TIME_MIN_THIN:
            return self._call(near, "line_time")
        if len(line_deps) >= TRACK_LINE_MIN_DEPARTURES:
            return self._call(line_deps, "line")
        return None

    @staticmethod
    def _call(departures: list[Departure], basis: str) -> HistoryCall:
        counts = Counter(d.track for d in departures)
        track, top = counts.most_common(1)[0]
        return HistoryCall(track, top / len(departures), len(departures), basis)


def score_history(model: HistoryModel, targets: list[Departure]) -> tuple[int, int]:
    """Replays the history pick for each posted target using only departures from
    earlier service days. Returns (calls, hits)."""
    calls = hits = 0
    for t in targets:
        call = model.predict(
            t.train_id, t.line, t.minute_of_day, before=t.scheduled_time - _REPLAY_GAP
        )
        if call is None:
            continue
        calls += 1
        hits += call.track == t.track
    return calls, hits


def coord_key(lat: float | None, lon: float | None) -> tuple[float, float] | None:
    if lat is None or lon is None:
        return None
    return (round(lat, 4), round(lon, 4))


def build_codebook(targets: list[Departure], readings) -> dict[tuple[float, float], tuple[str, int, float]]:
    """readings: (train_id, scheduled_time, signal_track, latitude, longitude,
    observed_at). Each departure votes once per coordinate it showed before the
    board posted; keeps coordinates that clear the departure-count and purity
    bars. Returns {(lat, lon): (track, departures, purity)}."""
    posted = {(t.train_id, t.scheduled_time): t for t in targets}
    seen: set[tuple] = set()
    votes: dict[tuple[float, float], Counter] = defaultdict(Counter)
    for train_id, scheduled_time, _, lat, lon, observed_at in readings:
        t = posted.get((train_id, scheduled_time))
        key = coord_key(lat, lon)
        if t is None or key is None or observed_at >= t.first_posted_at:
            continue
        if (train_id, scheduled_time, key) in seen:
            continue
        seen.add((train_id, scheduled_time, key))
        votes[key][t.track] += 1
    book = {}
    for key, counts in votes.items():
        total = sum(counts.values())
        track, top = counts.most_common(1)[0]
        if total >= TRACK_COORD_MIN_DEPARTURES and top / total >= TRACK_COORD_MIN_PURITY:
            book[key] = (track, total, top / total)
    return book


def signal_calls(readings, codebook) -> list[tuple[str, datetime, str, datetime]]:
    """Turns raw readings into (train_id, scheduled_time, track, observed_at) calls:
    the decoded circuit if any, else the board coordinate's codebook track."""
    calls = []
    for train_id, scheduled_time, signal_track, lat, lon, observed_at in readings:
        track = signal_track
        if track is None:
            entry = codebook.get(coord_key(lat, lon))
            track = entry[0] if entry else None
        if track:
            calls.append((train_id, scheduled_time, track, observed_at))
    return calls


def score_signal(targets: list[Departure], readings) -> tuple[int, int, float | None]:
    """readings: (train_id, scheduled_time, track, observed_at) signal calls (see
    signal_calls). A call is the last reading before the board posted; lead time
    is from the first such reading to departure. Returns
    (calls, hits, median_lead_minutes)."""
    by_key: dict[tuple[str, datetime], list[tuple[datetime, str]]] = defaultdict(list)
    for train_id, scheduled_time, signal_track, observed_at in readings:
        by_key[(train_id, scheduled_time)].append((observed_at, signal_track))

    calls = hits = 0
    leads: list[float] = []
    for t in targets:
        before_post = sorted(
            r for r in by_key.get((t.train_id, t.scheduled_time), []) if r[0] < t.first_posted_at
        )
        if not before_post:
            continue
        calls += 1
        hits += before_post[-1][1] == t.track
        leads.append((t.scheduled_time - before_post[0][0]).total_seconds() / 60)
    return calls, hits, (median(leads) if leads else None)


def _upsert_accuracy(session, station_code, method, departures, calls, hits, lead, now):
    values = {
        "window_days": TRACK_ACCURACY_WINDOW_DAYS,
        "departures": departures,
        "calls": calls,
        "hits": hits,
        "median_lead_minutes": lead,
        "computed_at": now,
    }
    stmt = insert(TrackMethodAccuracy).values(station_code=station_code, method=method, **values)
    session.execute(
        stmt.on_conflict_do_update(index_elements=["station_code", "method"], set_=values)
    )


def run(station_code: str = NY_PENN_STATION_CODE) -> dict:
    init_db()
    now = datetime.now(timezone.utc)
    history_start = now - timedelta(days=TRACK_HISTORY_DAYS)
    accuracy_start = now - timedelta(days=TRACK_ACCURACY_WINDOW_DAYS)

    with get_session() as session:
        rows = session.execute(
            select(
                TrackAssignment.train_id,
                TrackAssignment.scheduled_time,
                TrackAssignment.line,
                TrackAssignment.track,
                TrackAssignment.observed_at,
            ).where(
                TrackAssignment.station_code == station_code,
                TrackAssignment.scheduled_time >= history_start,
            )
        ).all()
        departures = collapse_departures(rows)
        posted = [d for d in departures if d.track and d.scheduled_time <= now]
        model = HistoryModel(posted)

        # Predictions: one per train number seen in the window, latest line/time.
        latest_by_train: dict[str, Departure] = {}
        for d in sorted(departures, key=lambda d: d.scheduled_time):
            latest_by_train[d.train_id] = d

        session.execute(delete(TrackPrediction).where(TrackPrediction.station_code == station_code))
        counts = Counter()
        for train_id, d in latest_by_train.items():
            call = model.predict(train_id, d.line, d.minute_of_day)
            if call is None:
                counts["skipped"] += 1
                continue
            confidence = _confidence_tier(call.sample_size, call.share, call.basis)
            session.add(
                TrackPrediction(
                    train_id=train_id,
                    station_code=station_code,
                    predicted_track=call.track,
                    confidence=confidence,
                    sample_size=call.sample_size,
                    top_track_share=call.share,
                    basis=call.basis,
                    computed_at=now,
                )
            )
            counts[call.basis] += 1

        # Accuracy over the recent window, against what the board posted.
        targets = [d for d in posted if d.scheduled_time >= accuracy_start]
        h_calls, h_hits = score_history(model, targets)
        _upsert_accuracy(session, station_code, "history", len(targets), h_calls, h_hits, None, now)

        readings = session.execute(
            select(
                TrackSignalReading.train_id,
                TrackSignalReading.scheduled_time,
                TrackSignalReading.signal_track,
                TrackSignalReading.latitude,
                TrackSignalReading.longitude,
                TrackSignalReading.observed_at,
            ).where(
                TrackSignalReading.station_code == station_code,
                TrackSignalReading.scheduled_time >= history_start,
            )
        ).all()
        # Learned from the full history window, then scored on the recent one --
        # coordinate calls are therefore partly in-sample until the codebook has
        # weeks of data behind it; circuit calls never are.
        codebook = build_codebook(posted, readings)
        session.execute(
            delete(TrackCoordinateCodebook).where(TrackCoordinateCodebook.station_code == station_code)
        )
        for (lat, lon), (track, n, purity) in codebook.items():
            session.add(
                TrackCoordinateCodebook(
                    station_code=station_code, latitude=lat, longitude=lon, track=track,
                    departures=n, purity=purity, computed_at=now,
                )
            )
        recent = [r for r in readings if r.scheduled_time >= accuracy_start]
        s_calls, s_hits, s_lead = score_signal(targets, signal_calls(recent, codebook))
        _upsert_accuracy(session, station_code, "signal", len(targets), s_calls, s_hits, s_lead, now)

    def pct(hits, calls):
        return f"{hits}/{calls} ({hits / calls:.0%})" if calls else "no calls"

    print(
        f"[compute_track_predictions] station={station_code}: {len(departures)} departures "
        f"in {TRACK_HISTORY_DAYS}d ({len(posted)} posted); predictions: {counts['train']} per-train, "
        f"{counts['line_time']} line/time, {counts['line']} line, {counts['skipped']} with no "
        f"history; codebook: {len(codebook)} board coordinates"
    )
    print(
        f"[compute_track_predictions] last {TRACK_ACCURACY_WINDOW_DAYS}d, {len(targets)} posted "
        f"departures: history {pct(h_hits, h_calls)}, signal {pct(s_hits, s_calls)}"
        + (f", signal median lead {s_lead:.0f} min" if s_lead is not None else "")
    )
    return {
        "predictions": counts["train"] + counts["line_time"] + counts["line"],
        "codebook": len(codebook),
        "history": (h_calls, h_hits),
        "signal": (s_calls, s_hits, s_lead),
    }


if __name__ == "__main__":
    run()
