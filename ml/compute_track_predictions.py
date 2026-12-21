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

import json
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
    TrackCircuitCodebook,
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


SEED_CODEBOOK_PATH = Path(__file__).resolve().parent / "data" / "beattheboard_codebook.json"
SEED_SOURCE = "beattheboard"


def coord_key(lat: float | None, lon: float | None) -> tuple[float, float] | None:
    # 5 dp: NJT's board coordinates come at 3-5 decimals, and some distinct
    # per-track points differ only in the 5th.
    if lat is None or lon is None:
        return None
    return (round(lat, 5), round(lon, 5))


@dataclass
class BookEntry:
    track: str
    observations: int
    purity: float
    source: str  # "beattheboard" (seed) | "ontrack" (learned from our own data)


def load_seed_codebooks(path: Path = SEED_CODEBOOK_PATH):
    """BeatTheBoard's published codebook (used with the author's permission; see
    data/README.md). Returns (coordinate_book, circuit_book)."""
    if not path.exists():
        return {}, {}
    raw = json.loads(path.read_text())
    coords, circuits = {}, {}
    for key, v in raw.get("gps", {}).items():
        lat, lon = (float(x) for x in key.split(","))
        coords[coord_key(lat, lon)] = BookEntry(str(v["track"]), int(v["n"]), float(v["purity"]), SEED_SOURCE)
    for key, v in raw.get("circuits", {}).items():
        circuits[key.strip().upper()] = BookEntry(str(v["track"]), int(v["n"]), float(v["purity"]), SEED_SOURCE)
    return coords, circuits


def learn_votes(targets: list[Departure], readings, key_of) -> dict:
    """Each posted departure votes once per key (coordinate or circuit) it showed
    before the board posted. readings: (train_id, scheduled_time, circuit,
    signal_track, latitude, longitude, observed_at)."""
    posted = {(t.train_id, t.scheduled_time): t for t in targets}
    seen: set[tuple] = set()
    votes: dict = defaultdict(Counter)
    for r in readings:
        t = posted.get((r[0], r[1]))
        key = key_of(r)
        if t is None or key is None or r[6] >= t.first_posted_at:
            continue
        if (r[0], r[1], key) in seen:
            continue
        seen.add((r[0], r[1], key))
        votes[key][t.track] += 1
    return votes


def merge_codebook(seed: dict, votes: dict) -> dict:
    """Seed entries, overridden by our own evidence. Once a key has at least
    TRACK_COORD_MIN_DEPARTURES of our own departures behind it, our data decides:
    kept (as "ontrack") if it clears TRACK_COORD_MIN_PURITY, dropped otherwise --
    so a seed entry that has stopped matching NY Penn removes itself."""
    book = dict(seed)
    for key, counts in votes.items():
        total = sum(counts.values())
        if total < TRACK_COORD_MIN_DEPARTURES:
            continue
        track, top = counts.most_common(1)[0]
        if top / total >= TRACK_COORD_MIN_PURITY:
            book[key] = BookEntry(track, total, top / total, "ontrack")
        else:
            book.pop(key, None)
    return book


def _coord_of(r):
    return coord_key(r[4], r[5])


def _circuit_of(r):
    return r[2].strip().upper() if r[2] else None


def signal_calls(readings, coord_book: dict, circuit_book: dict) -> list[tuple[str, datetime, str, datetime]]:
    """Raw readings -> (train_id, scheduled_time, track, observed_at) calls. Order
    of trust: the circuit codebook (exact, measured), the 22 - n circuit rule
    (signal_track), then the board coordinate codebook."""
    calls = []
    for r in readings:
        entry = circuit_book.get(_circuit_of(r))
        track = entry.track if entry else r[3]
        if track is None:
            entry = coord_book.get(_coord_of(r))
            track = entry.track if entry else None
        if track:
            calls.append((r[0], r[1], track, r[6]))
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
                TrackSignalReading.circuit,
                TrackSignalReading.signal_track,
                TrackSignalReading.latitude,
                TrackSignalReading.longitude,
                TrackSignalReading.observed_at,
            ).where(
                TrackSignalReading.station_code == station_code,
                TrackSignalReading.scheduled_time >= history_start,
            )
        ).all()
        # Seeded from BeatTheBoard's codebook, then corrected by our own posted
        # tracks over the history window. Accuracy is scored on the recent window;
        # learned entries are partly in-sample there, seed entries are not.
        seed_coords, seed_circuits = load_seed_codebooks()
        coord_book = merge_codebook(seed_coords, learn_votes(posted, readings, _coord_of))
        circuit_book = merge_codebook(seed_circuits, learn_votes(posted, readings, _circuit_of))

        session.execute(
            delete(TrackCoordinateCodebook).where(TrackCoordinateCodebook.station_code == station_code)
        )
        session.execute(
            delete(TrackCircuitCodebook).where(TrackCircuitCodebook.station_code == station_code)
        )
        for (lat, lon), e in coord_book.items():
            session.add(
                TrackCoordinateCodebook(
                    station_code=station_code, latitude=lat, longitude=lon, track=e.track,
                    departures=e.observations, purity=e.purity, source=e.source, computed_at=now,
                )
            )
        for circuit, e in circuit_book.items():
            session.add(
                TrackCircuitCodebook(
                    station_code=station_code, circuit=circuit, track=e.track,
                    observations=e.observations, purity=e.purity, source=e.source, computed_at=now,
                )
            )
        recent = [r for r in readings if r.scheduled_time >= accuracy_start]
        s_calls, s_hits, s_lead = score_signal(targets, signal_calls(recent, coord_book, circuit_book))
        _upsert_accuracy(session, station_code, "signal", len(targets), s_calls, s_hits, s_lead, now)

    def pct(hits, calls):
        return f"{hits}/{calls} ({hits / calls:.0%})" if calls else "no calls"

    print(
        f"[compute_track_predictions] station={station_code}: {len(departures)} departures "
        f"in {TRACK_HISTORY_DAYS}d ({len(posted)} posted); predictions: {counts['train']} per-train, "
        f"{counts['line_time']} line/time, {counts['line']} line, {counts['skipped']} with no "
        f"history; codebooks: {len(coord_book)} board coordinates, {len(circuit_book)} circuits "
        f"({sum(e.source == 'ontrack' for e in [*coord_book.values(), *circuit_book.values()])} "
        f"from our own data)"
    )
    print(
        f"[compute_track_predictions] last {TRACK_ACCURACY_WINDOW_DAYS}d, {len(targets)} posted "
        f"departures: history {pct(h_hits, h_calls)}, signal {pct(s_hits, s_calls)}"
        + (f", signal median lead {s_lead:.0f} min" if s_lead is not None else "")
    )
    return {
        "predictions": counts["train"] + counts["line_time"] + counts["line"],
        "codebook": (len(coord_book), len(circuit_book)),
        "history": (h_calls, h_hits),
        "signal": (s_calls, s_hits, s_lead),
    }


if __name__ == "__main__":
    run()
