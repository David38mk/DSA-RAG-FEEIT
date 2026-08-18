"""
Table 7 — multi-model comparison (Gemini vs Groq), auto-scored.

Reads the answers run_multi_model_comparison.py logged to queries.db for ONE
canonical run and scores them. The sweep sends the SAME retrieved context + SAME
prompt to every model, so quality is comparable across models here.

Scoping (added 2026-06-10):
  - Restricted to a single run_id (default: most recent multi_model_comparison
    run; override with --run). Earlier runs used different question sets, so
    mixing them would double-count the overlapping questions.
  - Per-model identity comes from the SESSION's 'model' label, not responses.model
    — successes stored the raw model id but failures the label, so grouping on
    responses.model split each model into two phantom rows.

Metrics per model (after collapsing resume duplicates to one row per cell):
  - Прашања: distinct questions attempted for the model in this run
  - N (одговорени): questions answered (success=1 AND not an API-error string)
  - Успех %: N / Прашања — so the 8b's free-tier TPM failures show honestly
  - Median latency + keyword coverage: over the SUCCESSFUL answers only, so
    "couldn't answer" is never conflated with "answered badly".

  Coverage caveat: a GROUNDED REFUSAL — correctly declining when the context
  lacks the info (see CONTEXT.md) — contains none of the answer-key terms, so it
  scores ~0 here. Coverage rates *answered* questions; it is not a verdict on
  refusals.

Run (after the sweep / resume):
    python validation/multimodel_table.py
    python validation/multimodel_table.py --run f487dd21
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3

import pandas as pd

from common import (
    DB_PATH,
    ROOT,
    is_bad_answer,
    load_json,
    save_fig,
    save_table,
    set_theme,
    warn_missing,
)
import matplotlib.pyplot as plt
import seaborn as sns

ANSWER_KEY = ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"

STOP = set("the and for are што се на и да го за од во со ги не е a of to in is".split())
WORD = re.compile(r"[a-zA-Zа-шА-ШёЁ0-9]+", re.UNICODE)


def keyfact_terms(facts: list[str]) -> set[str]:
    terms = set()
    for f in facts or []:
        for w in WORD.findall(f.lower()):
            if len(w) > 3 and w not in STOP:
                terms.add(w)
    return terms


def coverage(answer: str, terms: set[str]) -> float:
    if not terms:
        return float("nan")
    a = answer.lower()
    hit = sum(1 for t in terms if t in a)
    return hit / len(terms)


def _meta_field(meta_json: str, field: str):
    try:
        return json.loads(meta_json or "{}").get(field)
    except json.JSONDecodeError:
        return None


def latest_run_id(con: sqlite3.Connection) -> str | None:
    """run_id of the most recent multi_model_comparison session, or None."""
    rows = con.execute(
        "SELECT metadata FROM sessions ORDER BY started_at DESC"
    ).fetchall()
    for (meta_json,) in rows:
        meta = json.loads(meta_json or "{}") if meta_json else {}
        if meta.get("run_type") == "multi_model_comparison" and meta.get("run_id"):
            return meta["run_id"]
    return None


def load_answers(con: sqlite3.Connection, run_id: str) -> pd.DataFrame:
    """One row per response in the run, tagged with the session's model label."""
    df = pd.read_sql_query(
        """
        SELECT q.question AS question,
               s.metadata AS session_meta,
               r.answer   AS answer,
               r.success  AS success,
               r.timestamp AS ts,
               m.total_time_ms AS total
        FROM queries q
        JOIN sessions  s ON s.session_id = q.session_id
        JOIN responses r ON r.query_id  = q.query_id
        LEFT JOIN metrics m ON m.query_id = q.query_id
        """,
        con,
    )
    df["run_id"] = df["session_meta"].map(lambda x: _meta_field(x, "run_id"))
    df["model"] = df["session_meta"].map(lambda x: _meta_field(x, "model"))
    df = df[df["run_id"] == run_id].drop(columns=["session_meta", "run_id"])
    return df


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default=None,
                        help="run_id to score (default: most recent comparison run)")
    args = parser.parse_args()

    if not DB_PATH.exists():
        warn_missing("Table 7 multi-model", "no queries.db")
        return

    con = sqlite3.connect(str(DB_PATH))
    run_id = args.run or latest_run_id(con)
    if not run_id:
        con.close()
        warn_missing(
            "Table 7 multi-model",
            "no multi_model_comparison run in queries.db — run "
            "`python -m evaluation.scripts.run_multi_model_comparison` first",
        )
        return

    key = {q["question"]: keyfact_terms(q.get("key_facts", [])) for q in load_json(ANSWER_KEY)}
    df = load_answers(con, run_id)
    con.close()

    df = df[df["question"].isin(key.keys())]
    if df.empty:
        warn_missing("Table 7 multi-model", f"run {run_id} has no manual-30 answers yet")
        return

    # A response is a real answer only if logged success AND not an API-error string.
    df["is_good"] = df["success"].astype(bool) & ~df["answer"].map(is_bad_answer)

    # Resume appends a new row per re-attempt, so a (question, model) cell can hold
    # several rows (earlier-day failures + the eventual good one). Collapse to ONE
    # per cell — good preferred (latest), else latest failure — so "Прашања" counts
    # distinct questions attempted, not raw API calls. (dedupe_responses.py does the
    # same physically; this keeps the table correct even if it hasn't been run.)
    df = df.sort_values(["is_good", "ts"], ascending=[False, False])
    df = df.drop_duplicates(subset=["question", "model"], keep="first")

    # Quality (coverage, latency) over GOOD answers only; success% over attempts.
    good = df[df["is_good"]].copy()
    good["coverage"] = good.apply(
        lambda r: coverage(str(r["answer"]), key[r["question"]]), axis=1
    )

    attempts = df.groupby("model").size().rename("attempts")
    answered = good.groupby("model").size().rename("N")
    cov = good.groupby("model")["coverage"].mean().rename("avg_coverage")
    lat = good.groupby("model")["total"].median().rename("median_latency")

    g = pd.concat([attempts, answered, cov, lat], axis=1).reset_index()
    g["N"] = g["N"].fillna(0).astype(int)
    g["success"] = (g["N"] / g["attempts"] * 100).round(1)
    g["median_latency"] = g["median_latency"].round(0)
    g["avg_coverage"] = g["avg_coverage"].round(3)
    g = g.sort_values("avg_coverage", ascending=False, na_position="last")

    g = g[["model", "attempts", "N", "success", "median_latency", "avg_coverage"]]
    g.columns = [
        "Модел", "Прашања", "N (одговорени)", "Успех %",
        "Медијана латенција (ms)", "Покриеност (хевр.)",
    ]
    save_table(g, "table7_multimodel")

    set_theme()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    plot_df = g[g["N (одговорени)"] > 0]
    sns.barplot(plot_df, y="Модел", x="Покриеност (хевр.)", hue="Модел",
                legend=False, ax=ax)
    ax.set_title(
        "Покриеност со клучни факти по модел "
        "(хевристика, n=%d прашања, извршување бр. %s)" % (good["question"].nunique(), run_id)
    )
    for c in ax.containers:
        ax.bar_label(c, fmt="%.3f", padding=3, fontsize=9)
    save_fig(fig, "fig_multimodel_coverage")


if __name__ == "__main__":
    main()
