"""
Collapse duplicate responses to ONE per (question, model) within a run.

`--resume` re-attempts every not-yet-good (question, model) cell, and the run
script appends a fresh row each time (it's an append-only log). So a cell that
failed on three days before succeeding ends up with four rows — inflating the
attempt count and dragging success% down with phantom retries.

This keeps the BEST row per (session, question): a good answer if any (the most
recent one), otherwise the most recent failure — and deletes the rest, plus
their orphaned queries and metrics.

Usage:
    python -m evaluation.scripts.dedupe_responses --run <run_id> --dry-run
    python -m evaluation.scripts.dedupe_responses --run <run_id>
    python -m evaluation.scripts.dedupe_responses --all
"""

import argparse
import json
import sqlite3

from evaluation.scripts.run_multi_model_comparison import is_junk_answer

DB_PATH = "data/logs/queries.db"


def _session_ids_for_run(conn: sqlite3.Connection, run_id: str | None) -> set | None:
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


def _is_good(row) -> bool:
    return bool(row["success"]) and not is_junk_answer(row["answer"])


def dedupe(run_id: str | None, dry_run: bool) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    sids = _session_ids_for_run(conn, run_id)
    if sids is not None and not sids:
        print(f"No sessions found for run_id {run_id}.")
        conn.close()
        return

    base = (
        "SELECT r.response_id, r.query_id, q.session_id, q.question, "
        "r.timestamp AS rts, r.answer, r.success "
        "FROM responses r JOIN queries q ON q.query_id = r.query_id"
    )
    if sids is None:
        rows = conn.execute(base).fetchall()
    else:
        ph = ",".join("?" * len(sids))
        rows = conn.execute(f"{base} WHERE q.session_id IN ({ph})", tuple(sids)).fetchall()

    # Group by (session = run+model, question) — that's one comparison cell.
    groups: dict = {}
    for r in rows:
        groups.setdefault((r["session_id"], r["question"]), []).append(r)

    del_resp, del_query = [], []
    dups = 0
    for grp in groups.values():
        if len(grp) == 1:
            continue
        # Keeper: good first, then most recent. Everything else is a duplicate.
        ordered = sorted(grp, key=lambda r: (1 if _is_good(r) else 0, r["rts"] or 0), reverse=True)
        for r in ordered[1:]:
            dups += 1
            del_resp.append(r["response_id"])
            del_query.append(r["query_id"])

    print(f"Scope: {'run ' + run_id if run_id else 'ALL runs'}")
    print(f"Cells (question, model): {len(groups)} | duplicate rows to delete: {dups}")

    if not dups:
        conn.close()
        return
    if dry_run:
        print("[DRY RUN] nothing deleted. Re-run without --dry-run to apply.")
        conn.close()
        return

    rp = ",".join("?" * len(del_resp))
    qp = ",".join("?" * len(del_query))
    conn.execute(f"DELETE FROM responses WHERE response_id IN ({rp})", tuple(del_resp))
    conn.execute(f"DELETE FROM metrics   WHERE query_id    IN ({qp})", tuple(del_query))
    conn.execute(f"DELETE FROM queries   WHERE query_id    IN ({qp})", tuple(del_query))
    conn.commit()
    conn.close()
    print(f"Deleted {dups} duplicate rows. Each (question, model) cell now has one row "
          f"(good preferred).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", type=str, help="run_id to dedupe")
    group.add_argument("--all", action="store_true", help="dedupe across all runs")
    parser.add_argument("--dry-run", action="store_true", help="report only, delete nothing")
    args = parser.parse_args()

    dedupe(run_id=None if args.all else args.run, dry_run=args.dry_run)
