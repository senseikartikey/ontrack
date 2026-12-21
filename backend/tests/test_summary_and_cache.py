from datetime import datetime, timedelta, timezone

from models import ServiceAlert, TripUpdate

ORIGIN = "https://ontrack-rail.vercel.app"


def _seed(session):
    now = datetime.now(timezone.utc)
    session.add_all([
        TripUpdate(trip_id="100", line="NEC", direction="Eastbound", stop_id="Trenton",
                   scheduled_time=now + timedelta(minutes=5), delay_seconds=90, collected_at=now),
        ServiceAlert(alert_id="a1", line="NEC", header_text="Delays", description_text=None,
                     active_from=now, collected_at=now),
        ServiceAlert(alert_id="a2", line="MNE", header_text="Other line", description_text=None,
                     active_from=now, collected_at=now),
    ])
    session.commit()


def _without_as_of(d):
    return {k: v for k, v in d.items() if k != "as_of"} if isinstance(d, dict) else d


def test_summary_sections_match_their_own_endpoints(client, session):
    _seed(session)
    summary = client.get("/lines/NEC/summary").json()

    assert _without_as_of(summary["live"]) == _without_as_of(client.get("/lines/NEC/live").json())
    assert summary["prediction"] == client.get("/lines/NEC/predict").json()
    assert summary["scorecard"] == client.get("/lines/NEC/scorecard").json()
    assert _without_as_of(summary["data_confidence"]) == _without_as_of(
        client.get("/lines/NEC/data-confidence").json()
    )
    assert summary["alerts"] == client.get("/alerts?line=NEC").json()["alerts"]
    assert [a["alert_id"] for a in summary["alerts"]] == ["a1"]


def test_summary_unknown_line_is_404(client):
    assert client.get("/lines/NOPE/summary").status_code == 404


def test_cached_response_is_served_until_it_expires(client, session):
    first = client.get("/lines/NEC/live", headers={"Origin": ORIGIN})
    _seed(session)  # data changes after the first response was cached
    second = client.get("/lines/NEC/live", headers={"Origin": ORIGIN})

    assert first.headers["x-cache"] == "MISS" and second.headers["x-cache"] == "HIT"
    assert second.json()["trips"] == []  # still the cached answer
    assert second.headers["cache-control"].startswith("public, max-age=")


def test_cached_response_gets_cors_for_each_allowed_origin(client):
    client.get("/lines", headers={"Origin": ORIGIN})
    hit = client.get("/lines", headers={"Origin": "https://example.test"})
    stranger = client.get("/lines", headers={"Origin": "https://evil.test"})

    assert hit.headers["x-cache"] == "HIT"
    assert hit.headers["access-control-allow-origin"] == "https://example.test"
    assert "access-control-allow-origin" not in stranger.headers


def test_errors_and_health_are_not_cached(client):
    client.get("/lines/NOPE/live")
    assert "x-cache" not in client.get("/lines/NOPE/live").headers
    assert "x-cache" not in client.get("/health").headers
