"""
Creates (or replaces) the query_log view in queries.db.

The view joins queries + responses + metrics (+ sessions for app_version).
Run once, then browse it in DB Browser for SQLite or query it from Python.

Usage:
    python -m src.telemetry.create_views
"""

import sqlite3
from pathlib import Path

DB_PATH = Path("data/logs/queries.db")

VIEW_SQL = """
CREATE VIEW IF NOT EXISTS query_log AS
SELECT
    -- identity
    q.query_id,
    q.session_id,
    s.app_version,

    -- human-readable timestamp (SQLite stores REAL as Unix epoch)
    datetime(q.timestamp, 'unixepoch', 'localtime') AS asked_at,

    -- query
    q.question,
    q.language,
    q.intent,
    ROUND(q.intent_confidence, 3)                   AS intent_confidence,
    q.routing_method,
    q.n_results,

    -- response
    r.model,
    r.answer,
    r.sources,
    r.num_sources,
    CASE r.success WHEN 1 THEN 'ok' ELSE 'error' END AS status,
    r.error,

    -- timing (ms)
    m.retrieval_time_ms,
    m.generation_time_ms,
    m.total_time_ms,
    m.tokens_used

FROM queries q
LEFT JOIN sessions  s ON s.session_id  = q.session_id
LEFT JOIN responses r ON r.query_id    = q.query_id
LEFT JOIN metrics   m ON m.query_id    = q.query_id
ORDER BY q.timestamp DESC;
"""

DROP_SQL = "DROP VIEW IF EXISTS query_log;"


def create_views(db_path: Path = DB_PATH) -> None:
    if not db_path.exists():
        print(f"Database not found at {db_path} — start the app first to create it.")
        return

    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(DROP_SQL)   # replace cleanly if schema changed
        conn.execute(VIEW_SQL)
        conn.commit()

    print(f"View 'query_log' created in {db_path}")
    print("Open in DB Browser: Browse Data → select 'query_log'")
    print("Or query it:  SELECT * FROM query_log LIMIT 20;")


if __name__ == "__main__":
    create_views()
