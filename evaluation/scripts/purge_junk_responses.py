"""
Purge junk-as-success rows from the query log.

Older multi-model runs logged swallowed API failures (rate limit / denied /
timeout) as success=1 with the error text stored as the "answer" (see the
generators, which return errors as text instead of raising). Those rows poison
any aggregate. This deletes them — plus their orphaned queries/metrics — so a
`--resume` re-run can refill the gaps with clean data.

Usage:
    # see what WOULD be deleted (no changes):
    python -m evaluation.scripts.purge_junk_responses --run <run_id> --dry-run

    # actually delete:
    python -m evaluation.scripts.purge_junk_responses --run <run_id>

    # all runs (use with care):
    python -m evaluation.scripts.purge_junk_responses --all
"""

import argparse
import json
import sqlite3

from evaluation.scripts.run_multi_model_comparison import is_junk_answer

DB_PATH = "data/logs/queries.db"


def _session_ids_for_run(conn: sqlite3.Connection, run_id: str | None) -> set | None:
    """Session IDs belonging to a run_id, or None to mean 'all sessions'."""
    if run_id is None:
        return None
    sids = set()
    for row in conn.execute("SELECT session_id, metadata FROM sessions"):
        try:
            meta = json.loads(row["metadata"] or "{}")
        except json.JSONDecodeError:
            continue
        if meta.get("run_id") == run_id:
            sids.add(row["session_id"])
    return sids


def purge(run_id: str | None, dry_run: bool) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    sids = _session_ids_for_run(conn, run_id)
    if sids is not None and not sids:
        print(f"No sessions found for run_id {run_id}.")
        conn.close()
        return

    if sids is None:
        rows = conn.execute(
            "SELECT r.response_id, r.query_id, r.answer, r.success FROM responses r"
        ).fetchall()
    else:
        ph = ",".join("?" * len(sids))
        rows = conn.execute(
            f"SELECT r.response_id, r.query_id, r.answer, r.success "
            f"FROM responses r JOIN queries q ON q.query_id = r.query_id "
            f"WHERE q.session_id IN ({ph})",
            tuple(sids),
        ).fetchall()

    junk = [r for r in rows if r["success"] and is_junk_answer(r["answer"])]
    print(f"Scope: {'run ' + run_id if run_id else 'ALL runs'}")
    print(f"Responses scanned: {len(rows)} | junk-as-success to delete: {len(junk)}")

    if not junk:
        conn.close()
        return

    if dry_run:
        print("[DRY RUN] nothing deleted. Re-run without --dry-run to apply.")
        conn.close()
        return

    resp_ids = [r["response_id"] for r in junk]
    query_ids = [r["query_id"] for r in junk]
    rp = ",".join("?" * len(resp_ids))
    qp = ",".join("?" * len(query_ids))
    # Delete the junk responses, then their now-orphaned metrics + query rows.
    conn.execute(f"DELETE FROM responses WHERE response_id IN ({rp})", tuple(resp_ids))
    conn.execute(f"DELETE FROM metrics   WHERE query_id    IN ({qp})", tuple(query_ids))
    conn.execute(f"DELETE FROM queries   WHERE query_id    IN ({qp})", tuple(query_ids))
    conn.commit()
    conn.close()
    print(f"Deleted {len(junk)} junk responses (+ their metrics/queries). "
          f"Now run --resume {run_id or ''} to refill.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", type=str, help="run_id to purge")
    group.add_argument("--all", action="store_true", help="purge across all runs")
    parser.add_argument("--dry-run", action="store_true", help="report only, delete nothing")
    args = parser.parse_args()

    purge(run_id=None if args.all else args.run, dry_run=args.dry_run)
