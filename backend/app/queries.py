from .db import cursor
from .filters import MAX_WINDOW, OUTCOMES, UNATTRIBUTED

SOURCE_EXPR = f"COALESCE(cm.name, '{UNATTRIBUTED}')"
BASE = (
    "FROM calls c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)


def get_filter_options() -> dict:
    with cursor() as cur:
        cur.execute(f"SELECT DISTINCT {SOURCE_EXPR} AS source {BASE} ORDER BY 1")
        sources = [r["source"] for r in cur.fetchall()]
        cur.execute("SELECT min(started_at) AS min_date, max(started_at) AS max_date FROM calls")
        bounds = cur.fetchone()
    return {
        "sources": sources,
        "outcomes": OUTCOMES,
        "min_date": bounds["min_date"],
        "max_date": bounds["max_date"],
        "max_window_days": MAX_WINDOW.days,
    }
