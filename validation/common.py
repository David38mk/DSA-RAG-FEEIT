"""
Shared helpers for the thesis-validation suite.

Every validation script imports from here so that:
  - all figures share one seaborn theme (consistent look across the thesis),
  - every result is emitted THREE ways: a printed table, a CSV, and a markdown
    table (paste-ready for Word) + a 300 DPI PNG,
  - inputs are located relative to the repo root, no matter the CWD.

NOTHING here invents data. Scripts read live sources (ChromaDB, queries.db,
evaluation/results/*.json) or CSVs you fill in by hand.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Windows consoles default to cp1252 and mangle Cyrillic; force UTF-8 so the
# printed tables are readable. Files are always written UTF-8 regardless.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

import matplotlib

matplotlib.use("Agg")  # headless: write files, never open a window
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent          # repo root
RESULTS_DIR = ROOT / "evaluation" / "results"
DB_PATH = ROOT / "data" / "logs" / "queries.db"
VECTORSTORE_DIR = ROOT / "data" / "vectorstore"
CHROMA_COLLECTION = "dsa_rag_test"

OUT_DIR = Path(__file__).resolve().parent / "outputs"
MANUAL_DIR = Path(__file__).resolve().parent / "manual_inputs"
OUT_DIR.mkdir(exist_ok=True)
MANUAL_DIR.mkdir(exist_ok=True)

# ── Look & feel (one place, so every thesis figure matches) ───────────────────
PALETTE = ["#4472c4", "#ed7d31", "#70ad47", "#ffc000", "#7030a0"]


def set_theme() -> None:
    sns.set_theme(style="whitegrid", context="talk", palette=PALETTE)
    plt.rcParams.update(
        {
            "figure.dpi": 110,
            "savefig.dpi": 300,
            "font.size": 11,
            "axes.titlesize": 13,
            "axes.titleweight": "bold",
            "savefig.bbox": "tight",
            "figure.facecolor": "white",
        }
    )


# ── Emitters ──────────────────────────────────────────────────────────────────
def save_table(df: pd.DataFrame, name: str, *, index: bool = False) -> None:
    """Print + write CSV + write markdown for one table."""
    csv_path = OUT_DIR / f"{name}.csv"
    md_path = OUT_DIR / f"{name}.md"
    df.to_csv(csv_path, index=index, encoding="utf-8")
    md_path.write_text(df.to_markdown(index=index), encoding="utf-8")
    print(f"\n# {name}")
    print(df.to_markdown(index=index))
    print(f"  -> {csv_path.relative_to(ROOT)}")
    print(f"  -> {md_path.relative_to(ROOT)}")


def save_fig(fig, name: str) -> None:
    png = OUT_DIR / f"{name}.png"
    fig.savefig(png)
    plt.close(fig)
    print(f"  -> {png.relative_to(ROOT)}")


# ── Result-file discovery ─────────────────────────────────────────────────────
def latest_result(suffix: str) -> Path | None:
    """Newest evaluation/results/*_<suffix>.json, or None if absent.

    e.g. latest_result('routing_eval'), latest_result('llm_judge').
    Filenames are timestamp-prefixed, so lexical sort == chronological.
    """
    hits = sorted(RESULTS_DIR.glob(f"*_{suffix}.json"))
    return hits[-1] if hits else None


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def warn_missing(label: str, path_hint: str) -> None:
    print(f"  [SKIP] {label}: no data yet ({path_hint}).")


def is_bad_answer(s) -> bool:
    """True if a collected answer is an API failure, not a real answer.

    Both GroqGenerator and GeminiGenerator wrap any exception as the literal
    prefix 'Error generating response: ...' (groq_generator.py:76), so that
    plus near-empty are the only failure shapes. Precise — no false positives
    on real DSA answers.
    """
    s = str(s or "").strip()
    return len(s) < 10 or s.lower().startswith("error generating response")
