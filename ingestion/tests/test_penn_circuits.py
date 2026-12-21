from datetime import datetime, timedelta, timezone

import pytest

from penn_circuits import decode_ny_penn_track
from poll_track_assignments import _signal_readings


@pytest.mark.parametrize(
    "circuit,track",
    [
        ("AA-A180TK", "4"),  # BeatTheBoard's published example
        ("JO-AJO16TK", "6"),  # ditto, the letterless JO form
        ("JO-AJO13ATK", "9"),
        ("JO-AJO13BTK", "9"),
        ("AA-A210TK", "1"),
        ("AA-145R", "1"),  # the one route indication that means platform 1
        (" jo-ajo1tk ", "21"),
    ],
)
def test_decodes_penn_platform_circuits(circuit, track):
    assert decode_ny_penn_track(circuit) == track


@pytest.mark.parametrize(
    "circuit",
    [
        None,
        "",
        "JO-AJO13R",  # route indication, not a track circuit
        "AA-A220TK",  # 22 - 22 = 0: not a platform
        "RJ-193-1TK",  # another interlocking entirely
        "XX-A180TK",  # same suffix shape, not Penn's interlocking
    ],
)
def test_unknown_circuits_decode_to_nothing(circuit):
    assert decode_ny_penn_track(circuit) is None


NOW = datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc)


def _item(train_id, minutes, track=None):
    return {"train_id": train_id, "scheduled_time": NOW + timedelta(minutes=minutes), "track": track}


def test_signal_readings_pair_board_items_with_vehicles():
    items = [
        _item("3201", 20),  # unposted, on a platform circuit
        _item("3203", 25, track="7"),  # already posted: the board is the answer
        _item("3205", 200),  # too far out
        _item("3207", 30),  # not in the vehicle feed
        _item("3209", 10),  # in the feed, still out on the line
    ]
    vehicles = [
        {"ID": "3201", "ICS_TRACK_CKT": "AA-A180TK", "LATITUDE": "40.7505", "LONGITUDE": "-73.9935"},
        {"ID": "3203", "ICS_TRACK_CKT": "JO-AJO16TK"},
        {"ID": "3205", "ICS_TRACK_CKT": "JO-AJO16TK"},
        {"ID": "3209", "ICS_TRACK_CKT": "RJ-193-1TK", "LATITUDE": ""},
    ]
    readings = {r["train_id"]: r for r in _signal_readings(items, vehicles, NOW)}

    assert set(readings) == {"3201", "3209"}
    assert readings["3201"]["signal_track"] == "4"
    assert readings["3201"]["latitude"] == pytest.approx(40.7505)
    assert readings["3209"]["signal_track"] is None
    assert readings["3209"]["circuit"] == "RJ-193-1TK"
    assert readings["3209"]["latitude"] is None
