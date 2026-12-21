from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config import DATABASE_URL

# The API only reads. AUTOCOMMIT skips the BEGIN that psycopg2 sends before the first
# query and the ROLLBACK on session close: two database round trips per request that
# protect nothing when nothing is written. pool_pre_ping stays, because Supabase's
# pooler drops idle connections.
engine = create_engine(DATABASE_URL, pool_pre_ping=True, isolation_level="AUTOCOMMIT")
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
