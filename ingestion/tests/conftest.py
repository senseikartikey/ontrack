import os
import sys
from pathlib import Path

# The ingestion scripts import db.py, which builds an engine at import time. These
# tests never connect, so any syntactically valid URL is enough.
os.environ.setdefault("DATABASE_URL", "postgresql://unused:unused@localhost:5432/unused")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
