"""
Manual-30 hand-grading — Table 5' (n=30) + figures.

Two modes:

  python validation/grade_manual30.py --template
      Generate manual_inputs/grading_manual30.csv from the 30-question answer
      key. One row per question, empty grade columns for you to fill.
      (If collect_headtohead.py has run, the rag_answer / baseline_answer
      columns are already populated so you can read while you grade.)

  python validation/grade_manual30.py
      Read the filled CSV and produce the n=30 RAG-vs-baseline tables + figures.

GRADING COLUMNS you fill (symbols are forgiving — see _score):
  rag_correct, base_correct : ✓ / ~ / ✗   (or 1 / 0.5 / 0)
  rag_halluc, base_halluc   : 1 if the answer states a fact absent from / wrong
                              vs the course materials, else 0
  rag_lang_ok, base_lang_ok : 1 if answered in the expected language, else 0
  winner                    : rag / base / tie
  notes                     : free text
"""

from __future__ import annotations

import argparse

import pandas as pd

from common import MANUAL_DIR, load_json, save_fig, save_table, set_theme, ROOT
import matplotlib.pyplot as plt
import seaborn as sns

ANSWER_KEY = ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"
CSV_PATH = MANUAL_DIR / "grading_manual30.csv"

GRADE_COLS = [
    "rag_answer", "baseline_answer",
    "rag_correct", "base_correct",
    "rag_halluc", "base_halluc",
    "rag_lang_ok", "base_lang_ok",
    "winner", "notes",
]


def make_template() -> None:
    key = load_json(ANSWER_KEY)
    rows = []
    for q in key:
        row = {
            "id": q["id"],
            "category": q.get("category"),
            "language": q.get("language"),
            "question": q.get("question"),
        }
        for c in GRADE_COLS:
            row[c] = ""
        rows.append(row)
    df = pd.DataFrame(rows)
    if CSV_PATH.exists():
        # don't clobber grades already entered; merge answers only if present
        old = pd.read_csv(CSV_PATH, dtype=str).set_index("id")
        df = df.set_index("id")
        for col in old.columns:
            if col in df.columns:
                df[col] = old[col].combine_first(df[col])
        df = df.reset_index()
        print(f"Merged with existing {CSV_PATH.name} (kept your entries).")
    df.to_csv(CSV_PATH, index=False, encoding="utf-8")
    print(f"Template -> {CSV_PATH.relative_to(ROOT)}  ({len(df)} questions)")
    print("Fill rag_correct/base_correct (✓/~/✗), halluc (1/0), winner (rag/base/tie).")


def _score(v) -> float | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in {"✓", "✔", "v", "1", "1.0", "correct", "да", "tocno"}:
        return 1.0
    if s in {"~", "0.5", "partial", "delumno"}:
        return 0.5
    if s in {"✗", "x", "0", "0.0", "wrong", "ne", "не"}:
        return 0.0
    return None


def _flag(v) -> int | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in {"1", "yes", "y", "true", "да", "t"}:
        return 1
    if s in {"0", "no", "n", "false", "не", "f", ""}:
        return 0
    return None


def analyse() -> None:
    if not CSV_PATH.exists():
        print(f"No {CSV_PATH}. Run with --template first, then fill it in.")
        return
    df = pd.read_csv(CSV_PATH, dtype=str)
    df["rag_s"] = df["rag_correct"].map(_score)
    df["base_s"] = df["base_correct"].map(_score)
    graded = df[df["rag_s"].notna() & df["base_s"].notna()]
    n = len(graded)
    if n == 0:
        print("CSV present but no rows graded yet. Fill rag_correct/base_correct.")
        return
    print(f"Graded rows: {n}/{len(df)}")

    rag_h = df["rag_halluc"].map(_flag).fillna(0).sum()
    base_h = df["base_halluc"].map(_flag).fillna(0).sum()
    winner = df["winner"].str.strip().str.lower()
    rag_wins = (winner == "rag").sum()
    base_wins = (winner == "base").sum()
    ties = (winner == "tie").sum()

    summary = pd.DataFrame([
        ("Оценети прашања (n)", str(n)),
        ("Средна точност RAG (0–1)", f"{graded['rag_s'].mean():.3f}"),
        ("Средна точност основна (0–1)", f"{graded['base_s'].mean():.3f}"),
        ("Стапка на победи RAG", f"{rag_wins/max(rag_wins+base_wins+ties,1)*100:.1f}%"),
        ("Победи / порази / нерешено", f"{rag_wins} / {base_wins} / {ties}"),
        ("Халуцинации RAG", str(int(rag_h))),
        ("Халуцинации основна", str(int(base_h))),
    ], columns=["Метрика", "Вредност"])
    save_table(summary, "table5b_rag_vs_baseline_n30")

    # per-category accuracy
    by_cat = (
        graded.groupby("category")[["rag_s", "base_s"]].mean().mul(100).round(1).reset_index()
    )
    by_cat.columns = ["Категорија", "RAG точност %", "Основна точност %"]
    save_table(by_cat, "table5c_accuracy_by_category_n30")

    _figures(graded, by_cat, rag_wins, base_wins, ties, rag_h, base_h, n)


def _figures(graded, by_cat, rag_wins, base_wins, ties, rag_h, base_h, n) -> None:
    set_theme()
    # head-to-head 3-panel
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.8))
    panels = [
        ("Средна точност (0–1)", graded["rag_s"].mean(), graded["base_s"].mean(), "%.2f"),
        ("Стапка на победи (%)", rag_wins / max(rag_wins + base_wins + ties, 1) * 100,
         base_wins / max(rag_wins + base_wins + ties, 1) * 100, "%.0f"),
        ("Халуцинации (од %d)" % n, rag_h, base_h, "%d"),
    ]
    for ax, (title, rag, bsl, fmt) in zip(axes, panels):
        sub = pd.DataFrame({"Систем": ["RAG", "Основна"], "v": [rag, bsl]})
        sns.barplot(sub, x="Систем", y="v", hue="Систем", ax=ax, legend=False,
                    palette=["#4472c4", "#ed7d31"])
        ax.set_title(title); ax.set_xlabel(""); ax.set_ylabel("")
        for c in ax.containers:
            ax.bar_label(c, fmt=fmt, padding=3, fontweight="bold")
    fig.suptitle(f"RAG наспроти основна линија — рачно оценето (n={n})", fontweight="bold")
    save_fig(fig, "fig_rag_vs_baseline_n30")

    # per-category grouped bar
    long = by_cat.melt(id_vars="Категорија", var_name="Систем", value_name="Точност %")
    fig, ax = plt.subplots(figsize=(9, 5.5))
    sns.barplot(long, x="Категорија", y="Точност %", hue="Систем", ax=ax)
    ax.set_title("Точност по категорија (T/A/D/M/L/X)")
    ax.set_ylim(0, 109)
    for c in ax.containers:
        ax.bar_label(c, fmt="%.0f", padding=2, fontsize=9)
    save_fig(fig, "fig_accuracy_by_category_n30")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", action="store_true", help="generate/refresh the grading CSV")
    args = ap.parse_args()
    if args.template:
        make_template()
    else:
        analyse()


if __name__ == "__main__":
    main()
