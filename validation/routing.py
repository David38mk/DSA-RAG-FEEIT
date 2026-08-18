"""
Table 4 + figure — intent-routing accuracy by strategy.

Reads the newest evaluation/results/*_routing_eval.json (no re-run; the eval
already exists for 30 queries). Reports overall / technical / support accuracy
and BOTH mean and median latency per strategy — the median matters because the
hybrid strategy's latency is bimodal (fast rule-only vs slow LLM-fallback).

Run:  python validation/routing.py
"""

from __future__ import annotations

import statistics

import pandas as pd

from common import latest_result, load_json, save_fig, save_table, set_theme, warn_missing
import matplotlib.pyplot as plt
import seaborn as sns

METHOD_LABEL = {
    "rule_based": "Базирано на правила",
    "llm_based": "Базирано на LLM",
    "hybrid": "Хибридно",
}


def build(d: dict) -> pd.DataFrame:
    rows = []
    for key, label in METHOD_LABEL.items():
        if key not in d:
            continue
        b = d[key]
        lat = b.get("latencies") or []
        cats = b.get("by_category", {})
        rows.append({
            "Стратегија": label,
            "Точно/Вкупно": f"{b.get('correct')}/{b.get('total')}",
            "Вкупна точност": round(b.get("accuracy", 0) * 100, 1),
            "Технички": round(cats.get("TECHNICAL", {}).get("accuracy", 0) * 100, 1),
            "Поддршка": round(cats.get("SUPPORT", {}).get("accuracy", 0) * 100, 1),
            "Лат. просек (ms)": round(b.get("avg_latency_ms", 0), 1),
            "Лат. медијана (ms)": round(statistics.median(lat), 1) if lat else None,
        })
    return pd.DataFrame(rows)


def figure(df: pd.DataFrame) -> None:
    set_theme()
    long = df.melt(
        id_vars="Стратегија",
        value_vars=["Вкупна точност", "Технички", "Поддршка"],
        var_name="Категорија",
        value_name="Точност (%)",
    )
    fig, ax = plt.subplots(figsize=(9, 5.5))
    sns.barplot(long, x="Стратегија", y="Точност (%)", hue="Категорија", ax=ax)
    ax.set_title("Точност на класификација на намера по стратегија")
    ax.set_ylim(0, 109)
    ax.set_xlabel("")
    for c in ax.containers:
        ax.bar_label(c, fmt="%.1f", padding=2, fontsize=9)
    ax.legend(title="", loc="lower right")
    save_fig(fig, "fig_routing_accuracy")


def main() -> None:
    path = latest_result("routing_eval")
    if not path:
        warn_missing("Table 4 routing", "run evaluation/scripts/run_routing_eval.py")
        return
    d = load_json(path)
    print(f"source: {path.name}  (n={d.get('test_queries_count')} queries)")
    df = build(d)
    save_table(df, "table4_routing_accuracy")
    figure(df)


if __name__ == "__main__":
    main()
