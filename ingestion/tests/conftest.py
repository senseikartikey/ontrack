import os
import sys
from pathlib import Path

import pytest

# The ingestion scripts import db.py, which builds an engine at import time. Most tests
# never connect, so any syntactically valid URL is enough; the database tests need
# TEST_DATABASE_URL pointing at a throwaway Postgres (CI starts one) and skip without it.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
if "supabase" in TEST_DATABASE_URL or "pooler" in TEST_DATABASE_URL:
    pytest.exit("TEST_DATABASE_URL looks like the hosted database; refusing to wipe it.", returncode=2)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL or "postgresql://unused:unused@localhost:5432/unused"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def database():
    """The db module on empty tables, created the way the scheduled jobs create them."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    import db
    from models import Base

    Base.metadata.drop_all(db.engine)
    db.init_db()
    yield db
    Base.metadata.drop_all(db.engine)
