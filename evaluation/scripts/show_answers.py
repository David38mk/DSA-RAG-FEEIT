"""
Inspect the answers already stored in the query log.

Usage:
    python -m evaluation.scripts.show_answers                 # list all comparison runs
    python -m evaluation.scripts.show_answers --run <run_id>  # answers for one run
    python -m evaluation.scripts.show_answers --run <run_id> --junk-only
    python -m evaluation.scripts.show_answers --run <run_id> --good-only
    python -m evaluation.scripts.show_answers --run <run_id> --full   # full answer text
"""

import argparse
import json
import sqlite3
import textwrap

from evaluation.scripts.run_multi_model_comparison import is_junk_answer, is_permanent_failure

DB_PATH = "data/logs/queries.db"


def list_runs(conn: sqlite3.Connection) -> None:
    runs = {}
    for row in conn.execute("SELECT session_id, metadata FROM sessions"):
        try:
            m = json.loads(row["metadata"] or "{}")
        except json.JSONDecodeError:
            continue
        if m.get("run_type") == "multi_model_comparison" and m.get("run_id"):
            runs.setdefault(m["run_id"], set()).add(row["session_id"])

    if not runs:
        print("No multi_model_comparison runs in the DB yet.")
        return

    print(f"{'run_id':<12} {'responses':>9} {'good':>5} {'junk':>5}")
    print("-" * 36)
    for rid, sids in runs.items():
        ph = ",".join("?" * len(sids))
        rows = conn.execute(
            f"SELECT r.answer, r.success FROM responses r "
            f"JOIN queries q ON q.query_id=r.query_id "
            f"WHERE q.session_id IN ({ph})",
            tuple(sids),
        ).fetchall()
        good = sum(1 for x in rows if x["success"] and not is_junk_answer(x["answer"]))
        junk = sum(1 for x in rows if is_junk_answer(x["answer"]) or not x["success"])
        print(f"{rid:<12} {len(rows):>9} {good:>5} {junk:>5}")
    print("\nNext: python -m evaluation.scripts.show_answers --run <run_id>")


def show_run(conn: sqlite3.Connection, run_id: str, junk_only: bool,
             good_only: bool, full: bool) -> None:
    sids = set()
    label_by_sid = {}
    for row in conn.execute("SELECT session_id, metadata FROM sessions"):
        try:
            m = json.loads(row["metadata"] or "{}")
        except json.JSONDecodeError:
            continue
        if m.get("run_id") == run_id:
            sids.add(row["session_id"])
            label_by_sid[row["session_id"]] = m.get("model", "?")

    if not sids:
        print(f"No sessions for run_id {run_id}.")
        return

    ph = ",".join("?" * len(sids))
    rows = conn.execute(
        f"SELECT q.question, q.session_id, r.answer, r.success, r.error "
        f"FROM responses r JOIN queries q ON q.query_id=r.query_id "
        f"WHERE q.session_id IN ({ph}) "
        f"ORDER BY q.question",
        tuple(sids),
    ).fetchall()

    shown = 0
    for r in rows:
        junk = is_junk_answer(r["answer"]) or not r["success"]
        if junk_only and not junk:
            continue
        if good_only and junk:
            continue
        shown += 1
        label = label_by_sid.get(r["session_id"], "?")
        status = "JUNK/ERR" if junk else "ok"
        text = r["answer"] if r["answer"] else (r["error"] or "(empty)")
        print(f"\n[{status}] {label}")
        print(f"  Q: {r['question'][:90]}")
        if full:
            print(textwrap.indent(text, "  A: ")[:4000])
        else:
            snippet = text.strip().replace("\n", " ")[:160]
            print(f"  A: {snippet}")
    # Summary so the append-only log (many rows) isn't mistaken for many cells.
    cells, good, permafail = set(), set(), set()
    for r in rows:
        c = (r["session_id"], r["question"])
        cells.add(c)
        if r["success"] and not is_junk_answer(r["answer"]):
            good.add(c)
        elif is_permanent_failure(r["answer"]) or is_permanent_failure(r["error"]):
            permafail.add(c)
    permafail -= good
    transient = len(cells) - len(good) - len(permafail)
    models = {label_by_sid.get(sid, "?") for sid, _ in cells}
    questions = {q for _, q in cells}
    ceiling = len(models) * len(questions) - len(permafail)
    print(f"\n{shown} rows shown (filtered). Run {run_id}:")
    print(f"  {len(rows)} total rows  |  {len(cells)} cells (q x model)  "
          f"|  {len(rows) - len(cells)} duplicate retries (run dedupe_responses to drop)")
    print(f"  good={len(good)}  permanent-fail={len(permafail)}  transient/pending={transient}  "
          f"|  good ceiling = {ceiling}")
    print(f"  deduped truth: python validation/multimodel_table.py --run {run_id}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=str, default=None, help="run_id to inspect")
    parser.add_argument("--junk-only", action="store_true", help="only failed/junk answers")
    parser.add_argument("--good-only", action="store_true", help="only good answers")
    parser.add_argument("--full", action="store_true", help="print full answer text")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        if args.run:
            show_run(conn, args.run, args.junk_only, args.good_only, args.full)
        else:
            list_runs(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
