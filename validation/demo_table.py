# -*- coding: utf-8 -*-
"""
Qualitative demonstration table — built from REAL app traffic in queries.db.

Workflow:
  1. `python launch_app.py`  (Streamlit UI — record your video here)
  2. Ask the ten demo questions below, verbatim (copy-paste).
  3. `python validation/demo_table.py`  -> reads what the app logged and pairs
     each system answer with the desired answer (key_facts) from the test set.

Nothing is generated here — answers come straight from the telemetry the live
app wrote (QueryLogger -> queries.db), so the table is exactly what the video
shows. Questions not yet asked appear as "— (не извршено)".

Outputs:  validation/outputs/table_qualitative_demo.{md,csv}
          validation/outputs/qualitative_demo.json   (full answers)

Run:  python validation/demo_table.py
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd

from common import DB_PATH, OUT_DIR, ROOT, save_table

DATASET = ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"
SAMPLE_IDS = [1, 6, 9, 12, 13, 15, 20, 25, 27, 30]   # 2T 3A 1D 1M 2L 1X
ABRIDGE = 360
CAT = {"T": "Технички", "A": "Админ.", "D": "Домен-сродно",
       "M": "Мешано", "L": "Латиница-МК", "X": "Вон-опфат"}


def norm(s: str) -> str:
    return " ".join((s or "").lower().split())


def abridge(text: str) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= ABRIDGE else t[:ABRIDGE].rstrip() + " …[скратено]"


def latest_answers() -> dict:
    """Newest successful answer per (normalised) question, from queries.db."""
    if not DB_PATH.exists():
        return {}
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """
        SELECT q.question, q.language, q.intent, r.answer, r.num_sources,
               r.timestamp AS ts, m.total_time_ms
        FROM queries q
        JOIN responses r ON r.query_id = q.query_id
        LEFT JOIN metrics m ON m.query_id = q.query_id
        WHERE r.success = 1 AND r.answer IS NOT NULL
        ORDER BY r.timestamp ASC
        """
    ).fetchall()
    con.close()
    out = {}
    for row in rows:                       # ASC order => last write wins
        out[norm(row["question"])] = dict(row)
    return out


def main() -> None:
    queries = {q["id"]: q for q in json.loads(DATASET.read_text(encoding="utf-8"))}
    logged = latest_answers()

    table_rows, json_rows, found = [], [], 0
    for qid in SAMPLE_IDS:
        q = queries[qid]
        hit = logged.get(norm(q["question"]))
        if hit:
            found += 1
            ans, intent = hit["answer"], hit["intent"]
            lang, nsrc, ms = hit["language"], hit["num_sources"], hit["total_time_ms"]
        else:
            ans = intent = lang = nsrc = ms = None
        desired = "; ".join(q["key_facts"])
        table_rows.append({
            "#": qid,
            "Кат.": CAT.get(q["category"], q["category"]),
            "Прашање": q["question"],
            "Посакувано (клучни факти)": abridge(desired),
            "Одговор на системот": abridge(ans) if ans else "— (не извршено)",
            "Намера": intent or "—",
            "Јазик": lang or "—",
            "t (ms)": ms if ms is not None else "—",
        })
        json_rows.append({
            "id": qid, "category": q["category"], "question": q["question"],
            "expected_intent": q["expected_intent"],
            "expected_language": q["expected_response_language"],
            "routed_intent": intent, "detected_language": lang,
            "num_sources": nsrc, "total_time_ms": ms,
            "desired": q["key_facts"], "system_answer": ans,
        })

    save_table(pd.DataFrame(table_rows), "table_qualitative_demo")
    (OUT_DIR / "qualitative_demo.json").write_text(
        json.dumps(json_rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nMatched {found}/{len(SAMPLE_IDS)} demo questions in queries.db.")
    if found < len(SAMPLE_IDS):
        missing = [qid for qid, jr in zip(SAMPLE_IDS, json_rows) if jr["system_answer"] is None]
        print(f"Still to ask in the app: {missing}")


if __name__ == "__main__":
    main()
