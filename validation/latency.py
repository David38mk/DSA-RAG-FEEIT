"""
Table 6 — latency, from the live queries.db metrics table.

Reports MEDIAN / p95 / p99 rather than mean, because the raw data contains
rate-limit outliers (single requests of 30 000+ ms when the free-tier daily
token budget was exhausted mid-run). The median is the honest "normal" latency;
the max is reported separately and flagged.

Only successful responses are counted. Latency is also broken down per model.

Run:  python validation/latency.py
"""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from common import DB_PATH, save_fig, save_table, set_theme, warn_missing
import matplotlib.pyplot as plt
import seaborn as sns


def load() -> pd.DataFrame:
    con = sqlite3.connect(str(DB_PATH))
    df = pd.read_sql_query(
        """
        SELECT m.retrieval_time_ms AS retrieval, m.generation_time_ms AS generation,
               m.total_time_ms AS total, r.model AS model, r.success AS success
        FROM metrics m
        JOIN responses r ON r.query_id = m.query_id
        """,
        con,
    )
    con.close()
    return df


def pct(s: pd.Series, q: float) -> float:
    s = s.dropna()
    return float(np.percentile(s, q)) if len(s) else float("nan")


def table(df: pd.DataFrame) -> pd.DataFrame:
    ok = df[df["success"] == 1]
    rows = []
    for col, label in [("retrieval", "Пребарување"), ("generation", "Генерација"), ("total", "Вкупно")]:
        s = ok[col].dropna()
        rows.append({
            "Фаза": label,
            "Медијана (ms)": round(s.median(), 0) if len(s) else None,
            "p95 (ms)": round(pct(s, 95), 0),
            "p99 (ms)": round(pct(s, 99), 0),
            "Макс (ms) ⚠ rate-limit": round(s.max(), 0) if len(s) else None,
            "N": int(len(s)),
        })
    return pd.DataFrame(rows)


def table_by_model(df: pd.DataFrame) -> pd.DataFrame:
    ok = df[df["success"] == 1]
    g = (
        ok.groupby("model")["total"]
        .agg(N="count", median="median", p95=lambda s: pct(s, 95))
        .reset_index()
        .sort_values("median")
    )
    g.columns = ["Модел", "N", "Медијана вкупно (ms)", "p95 (ms)"]
    g["Медијана вкупно (ms)"] = g["Медијана вкупно (ms)"].round(0)
    g["p95 (ms)"] = g["p95 (ms)"].round(0)
    return g


def figure(df: pd.DataFrame) -> None:
    set_theme()
    ok = df[(df["success"] == 1) & df["total"].notna()].copy()
    # clip the rate-limit outliers for a readable distribution; note in title
    cap = 5000
    ok["total_clipped"] = ok["total"].clip(upper=cap)
    fig, ax = plt.subplots(figsize=(9, 5))
    sns.histplot(ok["total_clipped"], bins=30, ax=ax, color="#4472c4")
    ax.set_title(f"Распределба на вкупна латенција (отсечена на {cap} ms)")
    ax.set_xlabel("Вкупно ms по барање")
    ax.set_ylabel("Број барања")
    save_fig(fig, "fig_latency_dist")


def main() -> None:
    if not DB_PATH.exists():
        warn_missing("Table 6 latency", "no data/logs/queries.db")
        return
    df = load()
    if df.empty:
        warn_missing("Table 6 latency", "metrics table empty")
        return
    print(f"latency rows: {len(df)} (successful: {(df['success']==1).sum()})")
    save_table(table(df), "table6_latency")
    save_table(table_by_model(df), "table6_latency_by_model")
    figure(df)


if __name__ == "__main__":
    main()
