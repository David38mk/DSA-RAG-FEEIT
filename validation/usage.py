"""
Table 8 — telemetry from the live queries.db.

HONESTY NOTE: this database is the AUTHOR'S OWN development / testing traffic
(casual queries like "hey", "are you there yet?", multi-model comparison runs),
NOT real student usage. Presenting it as student usage would be a made-up claim.
The script therefore labels it as developer/test telemetry and additionally
flags how many queries look like throwaway/dev probes, so the thesis can either
(a) report it honestly as a system-shakeout log, or (b) leave Table 8 for the
future user study (already listed as future work).

Run:  python validation/usage.py
"""

from __future__ import annotations

import re
import sqlite3

import pandas as pd

from common import DB_PATH, save_fig, save_table, set_theme, warn_missing
import matplotlib.pyplot as plt
import seaborn as sns

# crude dev/test probe detector — only used to FLAG, never to silently drop
JUNK = re.compile(
    r"^(hey|hi|yes please|test query|are you there.*|why did you stop|"
    r"how are you|what are you.*|what can you answer|yes okay.*)$",
    re.IGNORECASE,
)


def load() -> pd.DataFrame:
    con = sqlite3.connect(str(DB_PATH))
    df = pd.read_sql_query(
        """
        SELECT q.question, q.language, q.intent, q.routing_method,
               r.success, m.total_time_ms
        FROM queries q
        LEFT JOIN responses r ON r.query_id = q.query_id
        LEFT JOIN metrics   m ON m.query_id = q.query_id
        """,
        con,
    )
    con.close()
    return df


def looks_garbled(s: str) -> bool:
    if not isinstance(s, str) or not s:
        return True
    # high share of replacement / non-word chars
    bad = sum(1 for ch in s if ch in "�?")
    return bad / max(len(s), 1) > 0.3


def summary(df: pd.DataFrame) -> pd.DataFrame:
    n = len(df)
    junk = df["question"].apply(lambda s: bool(JUNK.match(str(s).strip())) or looks_garbled(str(s))).sum()
    ok = df[df["success"] == 1]
    lat = df["total_time_ms"].dropna()
    rows = [
        ("Вкупно логирани барања", str(n)),
        ("  од кои dev/test проби (флагирани)", f"{junk}  ({junk/n*100:.0f}%)"),
        ("Стапка на успех", f"{(df['success']==1).mean()*100:.1f}%"),
        ("Барања на македонски (mk)", str(int((df['language']=='mk').sum()))),
        ("Барања на англиски (en)", str(int((df['language']=='en').sum()))),
        ("Барања TECHNICAL", str(int((df['intent'].str.lower()=='technical').sum()))),
        ("Барања SUPPORT", str(int((df['intent'].str.lower()=='support').sum()))),
        ("Медијана вкупна латенција (ms)", f"{lat.median():.0f}" if len(lat) else "—"),
    ]
    return pd.DataFrame(rows, columns=["Метрика", "Вредност"])


def figure(df: pd.DataFrame) -> None:
    set_theme()
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    lang = df["language"].fillna("unknown").value_counts().reset_index()
    lang.columns = ["language", "n"]
    sns.barplot(lang, x="language", y="n", hue="language", ax=axes[0], legend=False)
    axes[0].set_title("Барања по јазик")
    axes[0].set_xlabel(""); axes[0].set_ylabel("Број")
    for c in axes[0].containers:
        axes[0].bar_label(c, padding=2)

    intent = df["intent"].fillna("unknown").str.lower().value_counts().reset_index()
    intent.columns = ["intent", "n"]
    sns.barplot(intent, x="intent", y="n", hue="intent", ax=axes[1], legend=False)
    axes[1].set_title("Барања по намера")
    axes[1].set_xlabel(""); axes[1].set_ylabel("")
    for c in axes[1].containers:
        axes[1].bar_label(c, padding=2)
    fig.suptitle("Телеметрија (dev/test traffic, не студентска)", fontweight="bold")
    save_fig(fig, "fig_usage")


def main() -> None:
    if not DB_PATH.exists():
        warn_missing("Table 8 usage", "no data/logs/queries.db")
        return
    df = load()
    print(f"queries logged: {len(df)}")
    print("WARNING: this is developer/test telemetry, NOT student usage.")
    save_table(summary(df), "table8_usage")
    figure(df)


if __name__ == "__main__":
    main()
