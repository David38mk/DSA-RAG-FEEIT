"""
Scrub the grading CSV: blank any answer pair where RAG or baseline is an API
failure (503/429/empty), so the collector re-fetches exactly those rows.

Rows where BOTH answers are real are kept untouched (and their grades, if any).
If EITHER answer in a row is bad, both answer cells are blanked so the row is
recollected as a consistent pair.

Run:  python validation/scrub_grading.py
"""

from __future__ import annotations

import pandas as pd

from common import MANUAL_DIR, ROOT, is_bad_answer

CSV_PATH = MANUAL_DIR / "grading_manual30.csv"


def main() -> None:
    if not CSV_PATH.exists():
        print(f"No {CSV_PATH}.")
        return
    df = pd.read_csv(CSV_PATH, dtype=str).fillna("")

    cleared, kept = [], []
    for idx, row in df.iterrows():
        rag_bad = is_bad_answer(row.get("rag_answer", ""))
        base_bad = is_bad_answer(row.get("baseline_answer", ""))
        if rag_bad or base_bad:
            df.at[idx, "rag_answer"] = ""
            df.at[idx, "baseline_answer"] = ""
            cleared.append(str(row["id"]))
        else:
            kept.append(str(row["id"]))

    df.to_csv(CSV_PATH, index=False, encoding="utf-8")
    print(f"Kept (both answers good): {len(kept)} rows -> {', '.join(kept) or '—'}")
    print(f"Cleared (will be recollected): {len(cleared)} rows -> {', '.join(cleared) or '—'}")
    print(f"Saved {CSV_PATH.relative_to(ROOT)}")
    print("\nNext: python validation/collect_headtohead.py   (provider defaults to groq)")


if __name__ == "__main__":
    main()
