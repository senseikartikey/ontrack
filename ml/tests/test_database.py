"""Tests that need a real Postgres (TEST_DATABASE_URL; see conftest.py)."""
from sqlalchemy import text

from models import Base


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
