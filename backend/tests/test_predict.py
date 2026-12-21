from datetime import datetime, timedelta, timezone

from models import DelayBaseline, MLPrediction


def _bucket():
    now = datetime.now(timezone.utc)
    return now, {"line": "NEC", "hour_of_day": now.hour, "day_of_week": now.weekday()}


def _ml(age, **bucket):
    now = datetime.now(timezone.utc)
    return MLPrediction(
        **bucket, predicted_delay_seconds=840, model_version="lightgbm-v1",
        mae_seconds=200, baseline_mae_seconds=250, sample_size=5000, computed_at=now - age,
    )


def _baseline(**bucket):
    return DelayBaseline(**bucket, avg_delay_seconds=120, sample_size=40, computed_at=datetime.now(timezone.utc))


def test_fresh_model_prediction_is_preferred(client, session):
    _, b = _bucket()
    session.add_all([_ml(timedelta(hours=5), **b), _baseline(**b)])
    session.commit()

    body = client.get("/lines/NEC/predict").json()
    assert body["source"] == "ml_model" and body["predicted_delay_seconds"] == 840


def test_stale_model_prediction_falls_back_to_baseline(client, session):
    # The 2026-08-26 regression: a model that stopped beating the baseline kept
    # serving its last answer for months.
    _, b = _bucket()
    session.add_all([_ml(timedelta(days=30), **b), _baseline(**b)])
    session.commit()

    body = client.get("/lines/NEC/predict").json()
    assert body["source"] == "statistical_baseline" and body["predicted_delay_seconds"] == 120


def test_no_model_or_baseline_is_insufficient_data(client, session):
    _, b = _bucket()
    session.add(_ml(timedelta(days=30), **b))
    session.commit()

    assert client.get("/lines/NEC/predict").json()["status"] == "insufficient_data"
