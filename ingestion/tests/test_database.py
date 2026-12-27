"""Tests that need a real Postgres (TEST_DATABASE_URL; see conftest.py)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from models import Base, TrackAssignment
from poll_track_assignments import _load_latest_by_key

DEPARTS = datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc)


def _reading(train_id="3801", station="NY", departs=DEPARTS, minutes_before=60, track=None):
    return TrackAssignment(
        station_code=station,
        train_id=train_id,
        scheduled_time=departs,
        track=track,
        observed_at=departs - timedelta(minutes=minutes_before),
    )


def test_latest_reading_wins_per_departure(database):
    with database.get_session() as session:
        session.add_all(
            [
                _reading(minutes_before=5, track="7"),
                _reading(minutes_before=60, track=None),
                _reading(minutes_before=20, track="9"),
                _reading(train_id="3201", minutes_before=30, track=None),
            ]
        )
        session.flush()
        latest = _load_latest_by_key(session, "NY", {("3801", DEPARTS), ("3201", DEPARTS)})

    assert latest[("3801", DEPARTS)].track == "7"
    assert latest[("3801", DEPARTS)].observed_at == DEPARTS - timedelta(minutes=5)
    assert latest[("3201", DEPARTS)].track is None


def test_loads_only_the_departures_asked_for(database):
    """The egress regression: past days of the same train must stay in the database."""
    with database.get_session() as session:
        session.add_all(
            [_reading(departs=DEPARTS - timedelta(days=d), track="7") for d in range(30)]
            + [_reading(station="NP", track="1"), _reading(train_id="9999", track="2")]
        )
        session.flush()
        latest = _load_latest_by_key(session, "NY", {("3801", DEPARTS), ("new", DEPARTS)})
        assert _load_latest_by_key(session, "NY", set()) == {}

    assert set(latest) == {("3801", DEPARTS)}


def _tables_without_rls(conn) -> set[str]:
    return set(
        conn.execute(
            text(
                "SELECT relname FROM pg_class WHERE relkind = 'r' AND NOT relrowsecurity "
                "AND relnamespace = current_schema()::regnamespace"
            )
        ).scalars()
    )


def test_init_db_enables_row_level_security_on_every_table(database):
    with database.engine.connect() as conn:
        assert _tables_without_rls(conn) & set(Base.metadata.tables) == set()


def test_init_db_repairs_a_table_created_without_row_level_security(database):
    with database.engine.begin() as conn:
        conn.execute(text("ALTER TABLE track_signal_readings DISABLE ROW LEVEL SECURITY"))
        assert database.enable_row_level_security(conn) == ["track_signal_readings"]
        assert database.enable_row_level_security(conn) == []
