from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from config import DATABASE_URL
from models import Base

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def enable_row_level_security(conn) -> list[str]:
    """Turn on Row-Level Security for any of our tables that lack it; returns them.

    Supabase serves every public table over an auto-generated REST API, readable and
    writable by anyone with the project URL unless RLS is on. We never use that API,
    so RLS with no policies closes it, while our own connection (the `postgres` role,
    which owns the tables) is unaffected. Checked first because the ALTER takes an
    exclusive lock and this runs on every scheduled job.
    """
    missing = (
        conn.execute(
            text(
                "SELECT c.relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relkind = 'r' "
                "AND NOT c.relrowsecurity AND c.relname = ANY(:names) ORDER BY 1"
            ),
            {"names": list(Base.metadata.tables)},
        )
        .scalars()
        .all()
    )
    for name in missing:
        conn.execute(text(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY'))
    if missing:
        print(f"[init_db] enabled row-level security on: {', '.join(missing)}")
    return list(missing)


def init_db() -> None:
    Base.metadata.create_all(engine)
    # create_all never alters a table that already exists; columns added to an
    # existing /ml-owned table go here, idempotently.
    with engine.begin() as conn:
        conn.execute(
            text("ALTER TABLE track_predictions ADD COLUMN IF NOT EXISTS basis VARCHAR")
        )
        conn.execute(
            text("ALTER TABLE track_coordinate_codebook ADD COLUMN IF NOT EXISTS source VARCHAR")
        )
        enable_row_level_security(conn)


@contextmanager
def get_session() -> Session:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
