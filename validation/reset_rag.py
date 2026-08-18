"""
Reset RAG answers for re-collection after the retrieval code fixes (2026-06-09).

Why: the code fixes changed retrieval behaviour for SUPPORT/MIXED-routed queries
— SUPPORT now surfaces 14 chunks to the LLM instead of 7 (hybrid_search final
slice is intent-aware), and intent is resolved once instead of twice. So RAG
answers for those rows, collected under the OLD code, no longer reflect the
deployed (and thesis-described) system and must be regenerated on Groq.

Pure-technical rows (categories T, D) are byte-identical old↔new: they route
TECHNICAL with high rule-confidence (rules-only, no LLM step) and were already
top-7, so the fixes don't touch them. They are KEPT by default.

This clears ONLY the rag_answer column for the affected categories. It keeps
every baseline_answer (no retrieval → unaffected by the fix) and any grades.
A timestamped .bak copy of the CSV is written first.

Usage (from repo root or validation/):
    python validation/reset_rag.py            # clear rag_answer for A,M,L,X
    python validation/reset_rag.py --all      # clear rag_answer for ALL 30 (uniform provenance)
    python validation/reset_rag.py --categories A,M,L,X,D

After this:  python validation/collect_headtohead.py --provider groq
"""

from __future__ import annotations

import argparse
import csv
import shutil
from pathlib import Path

CSV = Path(__file__).resolve().parent / "manual_inputs" / "grading_manual30.csv"

# Categories whose retrieval changed under the fixes (route to SUPPORT/MIXED or
# can hit the LLM router). T (technical) + D (domain-adjacent) are unchanged.
AFFECTED_DEFAULT = {"A", "M", "L", "X"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true",
                    help="clear rag_answer for every row (uniform provenance)")
    ap.add_argument("--categories", default=None,
                    help="comma-separated category codes to clear (overrides default)")
    args = ap.parse_args()

    if args.all:
        targets = None  # all rows
    elif args.categories:
        targets = {c.strip().upper() for c in args.categories.split(",") if c.strip()}
    else:
        targets = set(AFFECTED_DEFAULT)

    with open(CSV, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    fields = list(rows[0].keys())

    # Safety backup (clearing is destructive; the old answers are stale but gone).
    bak = CSV.with_suffix(".csv.bak")
    shutil.copyfile(CSV, bak)

    cleared = 0
    by_cat: dict[str, int] = {}
    for r in rows:
        cat = (r.get("category") or "").strip().upper()
        if targets is not None and cat not in targets:
            continue
        if r.get("rag_answer", "").strip():
            r["rag_answer"] = ""
            cleared += 1
            by_cat[cat] = by_cat.get(cat, 0) + 1

    with open(CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    scope = "ALL categories" if targets is None else ", ".join(sorted(targets))
    print(f"Backup written: {bak.name}")
    print(f"Cleared {cleared} rag_answer cells (categories: {scope}).")
    if by_cat:
        print("  by category: " + ", ".join(f"{k}={v}" for k, v in sorted(by_cat.items())))
    print("Kept all baseline_answer cells and any grades.")
    print("\nNext: python validation/collect_headtohead.py --provider groq")


if __name__ == "__main__":
    main()
