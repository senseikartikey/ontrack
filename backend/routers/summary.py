"""GET /lines/{line}/summary: everything the line dashboard shows, in one request.

The dashboard used to make five requests per line (live, predict, scorecard, alerts,
data-confidence), each a separate round trip from the browser plus its own database
work. This composes the existing endpoint functions unchanged, so every section has
exactly the shape its own endpoint returns.

Sections fail independently: if one raises, it comes back as null and the rest still
render, matching how the dashboard already treated each panel's own request failing.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from config import RAIL_LINES
from db import get_db
from routers.alerts import list_alerts
from routers.data_confidence import get_data_confidence
from routers.lines import get_current_risk, get_live_status, get_scorecard

router = APIRouter(prefix="/lines", tags=["summary"])
log = logging.getLogger(__name__)


@router.get("/{line}/summary")
def get_line_summary(line: str, db: Session = Depends(get_db)):
    if line not in RAIL_LINES:
        raise HTTPException(status_code=404, detail=f"Unknown line: {line}")

    def section(name, compute):
        try:
            return compute()
        except Exception:
            log.exception("summary section %s failed for line %s", name, line)
            return None

    return {
        "line": line,
        "live": section("live", lambda: get_live_status(line, db)),
        "prediction": section("prediction", lambda: get_current_risk(line, db)),
        "scorecard": section("scorecard", lambda: get_scorecard(line, db)),
        "alerts": section("alerts", lambda: list_alerts(line, db)["alerts"]),
        "data_confidence": section("data_confidence", lambda: get_data_confidence(line, db)),
    }
