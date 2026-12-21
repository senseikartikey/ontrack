from datetime import datetime, timedelta, timezone

from compute_track_predictions import (
    Departure,
    HistoryModel,
    _confidence_tier,
    BookEntry,
    collapse_departures,
    learn_votes,
    load_seed_codebooks,
    merge_codebook,
    signal_calls,
    score_history,
    score_signal,
)

# 17:30 UTC == 12:30 ET in December.
BASE = datetime(2026, 12, 1, 17, 30, tzinfo=timezone.utc)


def day(n, minutes=0):
    return BASE + timedelta(days=n, minutes=minutes)


def dep(train, n, track, line="No Jersey Coast", minutes=0):
    t = day(n, minutes)
    return Departure(train, t, line, track, t - timedelta(minutes=10))


def test_one_departure_polled_many_times_is_one_vote():
    t = day(0)
    rows = [
        ("3201", t, "No Jersey Coast", None, t - timedelta(minutes=40)),
        ("3201", t, "No Jersey Coast", None, t - timedelta(minutes=20)),
        ("3201", t, "No Jersey Coast", "10", t - timedelta(minutes=9)),
        ("3201", t, "No Jersey Coast", "10", t - timedelta(minutes=4)),
    ]
    [d] = collapse_departures(rows)
    assert d.track == "10"
    assert d.first_posted_at == t - timedelta(minutes=9)


def test_a_retrack_replaces_the_first_posted_value():
    t = day(0)
    rows = [
        ("3201", t, None, "10", t - timedelta(minutes=9)),
        ("3201", t, None, "12", t - timedelta(minutes=3)),
    ]
    [d] = collapse_departures(rows)
    assert d.track == "12"
    assert d.first_posted_at == t - timedelta(minutes=9)


def test_per_train_history_wins_when_the_train_has_enough():
    model = HistoryModel([dep("3201", n, "10") for n in range(4)] + [dep("3201", 4, "12")])
    call = model.predict("3201", "No Jersey Coast", 750)
    assert (call.track, call.basis, call.sample_size) == ("10", "train", 5)
    assert call.share == 0.8


def test_falls_back_line_time_then_line_then_gives_up():
    # Twelve departures of other trains on the line around 12:30 ET, one far off.
    posted = [dep(f"32{n:02d}", n, "7", minutes=(n % 3) * 10) for n in range(12)]
    posted.append(dep("3299", 0, "1", minutes=240))
    model = HistoryModel(posted)

    call = model.predict("3301", "No Jersey Coast", 750)
    assert (call.track, call.basis, call.sample_size) == ("7", "line_time", 12)
    # Nothing near 14:30 ET on the line: the line's overall habit, still a guess.
    far = model.predict("3301", "No Jersey Coast", 750 + 120)
    assert (far.track, far.basis, far.sample_size) == ("7", "line", 13)
    assert model.predict("3301", "Raritan Valley", 750) is None
    assert model.predict("3301", None, 750) is None


def test_a_train_seen_once_still_gets_a_low_guess():
    model = HistoryModel([dep("3201", 0, "10")])
    call = model.predict("3201", "Raritan Valley", 750)
    assert (call.track, call.basis, call.sample_size) == ("10", "train", 1)
    assert _confidence_tier(call.sample_size, call.share, call.basis) == "low"


def test_line_time_is_never_rated_above_low():
    assert _confidence_tier(50, 1.0, "line_time") == "low"
    assert _confidence_tier(10, 0.7, "train") == "high"
    assert _confidence_tier(2, 1.0, "train") == "low"


def test_history_replay_only_sees_earlier_days():
    posted = [dep("3201", n, "10") for n in range(3)] + [dep("3201", 3, "4")]
    model = HistoryModel(posted)
    # Day 3's call may only use days 0-2 (all "10"), so it misses its own "4".
    calls, hits = score_history(model, [posted[3]])
    assert (calls, hits) == (1, 0)
    # Day 0 has nothing earlier at all: no call.
    assert score_history(model, [posted[0]]) == (0, 0)


def test_signal_scoring_uses_the_last_reading_before_the_board():
    target = dep("3201", 0, "4")  # posted 10 minutes before departure
    t = target.scheduled_time
    readings = [
        ("3201", t, "6", t - timedelta(minutes=30)),
        ("3201", t, "4", t - timedelta(minutes=25)),
        ("3201", t, "9", t - timedelta(minutes=5)),  # after posting: not a call
        ("3203", t, "4", t - timedelta(minutes=25)),  # another train
    ]
    calls, hits, lead = score_signal([target], readings)
    assert (calls, hits, lead) == (1, 1, 30.0)
    assert score_signal([dep("3205", 0, "4")], readings) == (0, 0, None)


def _reading(d, coord=None, circuit=None, signal_track=None, minutes_before=25):
    lat, lon = coord or (None, None)
    return (d.train_id, d.scheduled_time, circuit, signal_track, lat, lon,
            d.scheduled_time - timedelta(minutes=minutes_before))


def test_learned_codebook_keeps_pure_keys_and_drops_contradicted_seeds():
    targets, readings = [], []
    for n in range(6):
        a = dep(f"A{n}", n, "1")
        b = dep(f"B{n}", n, "11" if n < 3 else "12")  # mixed: not trustworthy
        targets += [a, b]
        readings += [_reading(a, (40.7511, -73.9948)), _reading(a, (40.7511, -73.9948), minutes_before=20)]
        readings += [_reading(b, (40.7499, -73.9922))]
    seed = {
        (40.7499, -73.9922): BookEntry("11", 3329, 0.999, "beattheboard"),
        (40.7506, -73.9939): BookEntry("13", 5211, 1.0, "beattheboard"),  # we never saw it
    }
    book = merge_codebook(seed, learn_votes(targets, readings, lambda r: (r[4], r[5]) if r[4] else None))

    assert book[(40.7511, -73.9948)] == BookEntry("1", 6, 1.0, "ontrack")  # one vote per departure
    assert (40.7499, -73.9922) not in book  # our own data contradicts the seed
    assert book[(40.7506, -73.9939)].source == "beattheboard"  # untouched seed stays


def test_signal_call_order_circuit_book_then_rule_then_coordinates():
    d = dep("3201", 0, "4")
    coords = {(40.7511, -73.9948): BookEntry("1", 9, 1.0, "beattheboard")}
    circuits = {"AA-A91TK": BookEntry("13", 26, 1.0, "beattheboard")}
    calls = signal_calls(
        [
            _reading(d, (40.7511, -73.9948), circuit="aa-a91tk"),  # circuit book wins
            _reading(d, (40.7511, -73.9948), circuit="AA-A180TK", signal_track="4"),
            _reading(d, (40.7511, -73.9948)),  # coordinates only
            _reading(d, (40.7000, -73.9000)),  # nothing known
        ],
        coords,
        circuits,
    )
    assert [c[2] for c in calls] == ["13", "4", "1"]
    assert score_signal([d], calls[1:2]) == (1, 1, 25.0)


def test_the_vendored_seed_loads():
    coords, circuits = load_seed_codebooks()
    assert coords[(40.7511, -73.9948)].track == "1"
    assert coords[(40.75077, -73.99413)].track == "2"  # 5 dp kept distinct
    assert circuits["AA-A180TK"].track == "4"
    assert len(coords) == 14 and len(circuits) == 34
