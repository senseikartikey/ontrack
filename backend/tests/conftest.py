"""Backend test setup: a real Postgres, never the production database.

The queries lean on Postgres behaviour (timezone-aware timestamp comparisons, ILIKE,
DISTINCT ON-style grouping), so the suite runs against Postgres rather than SQLite.
Set TEST_DATABASE_URL to a throwaway database; CI starts one as a service container
(.github/workflows/ci.yml). Every test starts from empty tables, so this refuses to
run against anything that looks like the hosted database.
"""

import os
import sys
from pathlib import Path

import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
if not TEST_DATABASE_URL:
    pytest.exit("TEST_DATABASE_URL is not set; point it at a throwaway Postgres database.", returncode=2)
if "supabase" in TEST_DATABASE_URL or "pooler" in TEST_DATABASE_URL:
    pytest.exit("TEST_DATABASE_URL looks like the hosted database; refusing to wipe it.", returncode=2)

# Must be set before config/db are imported: db.py builds its engine at import time.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["CORS_ORIGINS"] = "https://ontrack-rail.vercel.app,https://example.test"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import cache  # noqa: E402
import db  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    models.Base.metadata.create_all(db.engine)
    yield


@pytest.fixture(autouse=True)
def _clean():
    tables = ", ".join(t.name for t in models.Base.metadata.sorted_tables)
    with db.engine.connect() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    cache.clear()
    yield


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def session():
    s = db.SessionLocal()
    yield s
    s.close()
