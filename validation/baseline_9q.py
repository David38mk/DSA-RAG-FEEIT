"""
Table 5 (n=9) + figure — RAG vs no-retrieval baseline.

Combines two existing result files, with one consistency guard: the LLM-judge
result records WHICH baseline run it scored (`source_baseline_result`). We load
THAT exact baseline for the keyword-coverage row, so the keyword and judge
numbers describe the same answers — important because two baseline runs exist
(2026-05-15 and a weaker 2026-05-16 retry).

This is the n=9 result already cited in the draft. The n=30 hand-graded result
comes later from grade_manual30.py.

Run:  python validation/baseline_9q.py
"""

from __future__ import annotations

import pandas as pd

from common import (
    RESULTS_DIR,
    latest_result,
    load_json,
    save_fig,
    save_table,
    set_theme,
    warn_missing,
)
import matplotlib.pyplot as plt
import seaborn as sns


def build_table(base: dict, judge: dict | None) -> pd.DataFrame:
    ba = base["aggregated"]
    rows = [
        ("Покриеност со клучни зборови (RAG)", f"{ba['rag_avg_quality']:.3f}"),
        ("Покриеност со клучни зборови (основна)", f"{ba['baseline_avg_quality']:.3f}"),
    ]
    if judge:
        ja = judge["aggregated"]
        rows += [
            ("Стапка на победи RAG (LLM судија)", f"{ja['rag_win_rate']*100:.1f}%"),
            ("Точност RAG (1–5)", f"{ja['rag_avg_accuracy']:.2f}"),
            ("Точност основна (1–5)", f"{ja['baseline_avg_accuracy']:.2f}"),
            ("Халуцинации RAG", str(ja["rag_hallucinations"])),
            ("Халуцинации основна", str(ja["baseline_hallucinations"])),
            ("Победи / порази / нерешено", f"{ja['rag_wins']} / {ja['baseline_wins']} / {ja['ties']}"),
        ]
    return pd.DataFrame(rows, columns=["Метрика", "Вредност"])


def figure(base: dict, judge: dict | None) -> None:
    if not judge:
        return
    set_theme()
    ja = judge["aggregated"]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.8))
    pairs = [
        ("Точност (LLM судија, 1–5)", ja["rag_avg_accuracy"], ja["baseline_avg_accuracy"], "%.2f"),
        ("Стапка на победи (%)", ja["rag_win_rate"] * 100, ja["baseline_win_rate"] * 100, "%.0f"),
        ("Халуцинации (од %d)" % ja["n_queries"], ja["rag_hallucinations"], ja["baseline_hallucinations"], "%d"),
    ]
    for ax, (title, rag, bsl, fmt) in zip(axes, pairs):
        sub = pd.DataFrame({"Систем": ["RAG", "Основна"], "v": [rag, bsl]})
        sns.barplot(sub, x="Систем", y="v", hue="Систем", ax=ax, legend=False,
                    palette=["#4472c4", "#ed7d31"])
        ax.set_title(title)
        ax.set_xlabel("")
        ax.set_ylabel("")
        for c in ax.containers:
            ax.bar_label(c, fmt=fmt, padding=3, fontweight="bold")
    fig.suptitle("RAG наспроти основна линија без пребарување (n=%d)" % ja["n_queries"],
                 fontweight="bold")
    save_fig(fig, "fig_rag_vs_baseline_9q")


def main() -> None:
    judge_path = latest_result("llm_judge")
    judge = load_json(judge_path) if judge_path else None

    base_path = None
    if judge and judge.get("source_baseline_result"):
        cand = RESULTS_DIR / judge["source_baseline_result"]
        base_path = cand if cand.exists() else None
    if base_path is None:
        base_path = latest_result("baseline_comparison")

    if not base_path:
        warn_missing("Table 5 baseline", "run evaluation/scripts/run_baseline_comparison.py")
        return

    base = load_json(base_path)
    print(f"baseline source: {base_path.name}")
    print(f"judge source:    {judge_path.name if judge_path else '(none)'}")
    save_table(build_table(base, judge), "table5_rag_vs_baseline_9q")
    figure(base, judge)


if __name__ == "__main__":
    main()
