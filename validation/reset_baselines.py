"""
Reset the grading CSV for fair re-collection after the baseline-prompt fix.

Why: every baseline collected before the fix went through the full RAG system
prompt + empty context (which orders the model to refuse) — contaminated. They
must all be regenerated with the neutral prompt. Also, the 4 rows kept from the
first run had their RAG answer produced on Gemini; we re-collect those on Groq
so the whole evaluation is one model.

This clears:
  - ALL baseline_answer cells (every one is contaminated), and
  - rag_answer for the Gemini-sourced rows (2, 5, 8, 9),
keeping the 17 valid Groq RAG answers and any grades already entered.

After this:  python validation/collect_headtohead.py --provider groq
"""

from __future__ import annotations

import csv
from pathlib import Path

CSV = Path(__file__).resolve().parent / "manual_inputs" / "grading_manual30.csv"
# Rows whose RAG answer was produced on Gemini in the first run (the 4 "kept"
# rows). Everything else's RAG answer is from Groq. Re-collect these on Groq.
GEMINI_RAG_ROWS = {"2", "5", "8", "9"}


def main() -> None:
    with open(CSV, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    fields = rows[0].keys()

    cleared_base = cleared_rag = 0
    for r in rows:
        if r.get("baseline_answer", "").strip():
            r["baseline_answer"] = ""
            cleared_base += 1
        if r["id"] in GEMINI_RAG_ROWS and r.get("rag_answer", "").strip():
            r["rag_answer"] = ""
            cleared_rag += 1

    with open(CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    print(f"Cleared {cleared_base} baseline cells (all contaminated by the RAG prompt).")
    print(f"Cleared {cleared_rag} Gemini-sourced RAG cells (rows {', '.join(sorted(GEMINI_RAG_ROWS))}).")
    print("Kept the Groq RAG answers and any grades.")
    print("\nNext: python validation/collect_headtohead.py --provider groq")


if __name__ == "__main__":
    main()
