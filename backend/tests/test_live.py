from datetime import datetime, timedelta, timezone

from models import TripUpdate

NOW = datetime.now(timezone.utc)


def update(trip, stop, minutes_ago, delay=0, line="NEC", scheduled_in=10):
    return TripUpdate(
        trip_id=trip, line=line, direction="Eastbound", stop_id=stop,
        scheduled_time=NOW + timedelta(minutes=scheduled_in), delay_seconds=delay,
        collected_at=NOW - timedelta(minutes=minutes_ago),
    )


def test_live_returns_latest_reading_per_trip_within_window(client, session):
    session.add_all([
        update("100", "Trenton", minutes_ago=10, delay=60),
        update("100", "Princeton Junction", minutes_ago=2, delay=120),  # newer reading, same trip
        update("200", "Newark Penn Station", minutes_ago=45),           # outside 30-min window
    ])
    session.commit()

    body = client.get("/lines/NEC/live").json()

    assert [(t["trip_id"], t["stop_id"], t["delay_seconds"]) for t in body["trips"]] == [
        ("100", "Princeton Junction", 120)
    ]
    assert "feed_updated_at" not in body


def test_empty_live_reports_when_the_feed_last_wrote(client, session):
    session.add(update("200", "Newark Penn Station", minutes_ago=180))
    session.commit()

    body = client.get("/lines/NEC/live").json()

    assert body["trips"] == []
    updated = datetime.fromisoformat(body["feed_updated_at"])
    assert abs((NOW - timedelta(minutes=180) - updated).total_seconds()) < 1


def test_empty_live_with_no_data_ever(client):
    body = client.get("/lines/NEC/live").json()
    assert body["trips"] == [] and body["feed_updated_at"] is None


def test_unknown_line_is_404(client):
    assert client.get("/lines/NOPE/live").status_code == 404


def test_stations_and_board(client, session):
    session.add_all([
        update("100", "Newark Penn Station", minutes_ago=3, scheduled_in=20),
        update("300", "Newark Penn Station", minutes_ago=4, scheduled_in=5, line="NJCL"),
        update("400", "Hoboken", minutes_ago=5, line="MNE"),
    ])
    session.commit()

    assert client.get("/stations").json() == {"stations": ["Hoboken", "Newark Penn Station"]}

    board = client.get("/stations/newark%20penn%20station/board").json()  # case-insensitive
    assert board["station"] == "Newark Penn Station"
    assert [d["trip_id"] for d in board["departures"]] == ["300", "100"]  # by scheduled time
    assert "feed_updated_at" not in board


def test_quiet_station_board_carries_feed_age(client, session):
    session.add(update("100", "Trenton", minutes_ago=1))
    session.commit()

    board = client.get("/stations/Hoboken/board").json()
    assert board["departures"] == [] and board["feed_updated_at"] is not None
