from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from config import DATABASE_URL
from models import Base

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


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
