from datetime import datetime, timedelta, timezone

from models import (
    TrackAssignment,
    TrackCircuitCodebook,
    TrackCoordinateCodebook,
    TrackMethodAccuracy,
    TrackPrediction,
    TrackSignalReading,
)

NOW = datetime.now(timezone.utc)


def board(train, minutes_ahead, track=None, observed_ago=1):
    return TrackAssignment(
        station_code="NY", station_name="New York Penn Station", train_id=train,
        line="No Jersey Coast", destination="Long Branch", track=track,
        scheduled_time=(NOW + timedelta(minutes=minutes_ahead)).replace(second=0, microsecond=0),
        observed_at=NOW - timedelta(minutes=observed_ago),
    )


def signal(row, track, observed_ago=2, circuit="AA-A180TK", gps=(None, None)):
    return TrackSignalReading(
        station_code="NY", train_id=row.train_id, scheduled_time=row.scheduled_time,
        circuit=circuit, signal_track=track, latitude=gps[0], longitude=gps[1],
        observed_at=NOW - timedelta(minutes=observed_ago),
    )


def history(train, track):
    return TrackPrediction(
        train_id=train, station_code="NY", predicted_track=track, confidence="medium",
        sample_size=8, top_track_share=0.5, basis="train", computed_at=NOW,
    )


def test_posted_beats_signal_beats_history(client, session):
    posted = board("3201", 8, track="7")
    signalled = board("3203", 25)
    stale_signal = board("3205", 30)
    moved_off = board("3207", 35)
    history_only = board("3209", 50)
    nothing = board("3211", 60)
    session.add_all([posted, signalled, stale_signal, moved_off, history_only, nothing])
    session.add_all([
        signal(signalled, "4"),
        signal(stale_signal, "9", observed_ago=20),  # too old to trust
        signal(moved_off, "2", observed_ago=7),
        signal(moved_off, None, observed_ago=2, circuit="JO-AJO13R"),  # latest: off the platform
        history("3201", "10"), history("3203", "10"), history("3205", "12"),
        history("3207", "12"), history("3209", "14"),
    ])
    session.commit()

    body = client.get("/stations/ny/predicted-tracks").json()
    calls = {d["train_id"]: (d["track"], d["source"]) for d in body["departures"]}

    assert calls == {
        "3201": ("7", "posted"),
        "3203": ("4", "signal"),
        "3205": ("12", "history"),
        "3207": ("12", "history"),
        "3209": ("14", "history"),
        "3211": (None, None),
    }
    by_id = {d["train_id"]: d for d in body["departures"]}
    assert by_id["3203"]["predicted_track"] == "10"  # history kept alongside the signal
    assert by_id["3211"]["confidence"] == "insufficient_data"
    assert body["accuracy"] == {"signal": None, "history": None}


def test_accuracy_reports_measured_hit_rates(client, session):
    session.add_all([
        TrackMethodAccuracy(station_code="NY", method="signal", window_days=14, departures=200,
                            calls=160, hits=156, median_lead_minutes=27.5, computed_at=NOW),
        TrackMethodAccuracy(station_code="NY", method="history", window_days=14, departures=200,
                            calls=0, hits=0, median_lead_minutes=None, computed_at=NOW),
    ])
    session.commit()

    accuracy = client.get("/stations/NY/predicted-tracks").json()["accuracy"]

    assert accuracy["signal"]["hit_rate"] == 156 / 160
    assert accuracy["signal"]["median_lead_minutes"] == 27.5
    assert accuracy["history"]["hit_rate"] is None


def test_a_known_board_coordinate_is_a_signal_call(client, session):
    known = board("3201", 18)
    unknown = board("3203", 25)
    session.add_all([known, unknown])
    session.add_all([
        signal(known, None, circuit=None, gps=(40.7511, -73.9948)),
        signal(unknown, None, circuit=None, gps=(40.7400, -73.9000)),
        TrackCoordinateCodebook(station_code="NY", latitude=40.7511, longitude=-73.9948,
                                track="1", departures=40, purity=0.99, computed_at=NOW),
        history("3203", "10"),
    ])
    session.commit()

    calls = {
        d["train_id"]: (d["track"], d["source"])
        for d in client.get("/stations/NY/predicted-tracks").json()["departures"]
    }
    assert calls == {"3201": ("1", "signal"), "3203": ("10", "history")}


def test_circuit_codebook_covers_circuits_the_rule_cannot(client, session):
    row = board("3201", 18)
    session.add(row)
    session.add_all([
        signal(row, None, circuit="AA-A91TK", gps=(40.7511, -73.9948)),
        TrackCircuitCodebook(station_code="NY", circuit="AA-A91TK", track="13", observations=26,
                             purity=1.0, source="beattheboard", computed_at=NOW),
        TrackCoordinateCodebook(station_code="NY", latitude=40.7511, longitude=-73.9948,
                                track="1", departures=40, purity=0.99, source="beattheboard",
                                computed_at=NOW),
    ])
    session.commit()

    [dep] = client.get("/stations/NY/predicted-tracks").json()["departures"]
    assert (dep["track"], dep["source"]) == ("13", "signal")
