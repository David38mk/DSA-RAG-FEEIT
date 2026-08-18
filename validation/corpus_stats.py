"""
Tables 1-3 — corpus, chunking, and final index — from the LIVE ChromaDB.

Why ChromaDB and not a re-run of ingestion: the vector store is the single
source of truth for what the deployed system actually serves. Every chunk
carries metadata (doc_type, language, char_count, has_code, source), so the
real, current numbers are derivable directly — no pipeline re-run, no
made-up fields.

NOTE on Table 1: ChromaDB holds POST-chunk data. The raw "extracted documents
before chunking" count (the 1565/827 figure that drifted in the draft) is not
stored here. This script reports distinct SOURCE FILES per type (real) and the
indexed CHUNK counts (real). If you want the raw pre-chunk extraction count,
run the ingestion pipeline separately — but for the thesis, Table 3 (final
indexed corpus) is the number that matters and it is ground-truthed here.

Run:  python validation/corpus_stats.py
"""

from __future__ import annotations

import chromadb
import pandas as pd

from common import (
    CHROMA_COLLECTION,
    VECTORSTORE_DIR,
    save_fig,
    save_table,
    set_theme,
)
import matplotlib.pyplot as plt
import seaborn as sns


def load_metadata() -> pd.DataFrame:
    client = chromadb.PersistentClient(path=str(VECTORSTORE_DIR))
    col = client.get_collection(CHROMA_COLLECTION)
    got = col.get(include=["metadatas"])
    df = pd.DataFrame(got["metadatas"])
    # normalise types
    df["char_count"] = pd.to_numeric(df.get("char_count"), errors="coerce")
    df["has_code"] = df.get("has_code").astype(str).str.lower() == "true"
    return df


def table1_by_type(df: pd.DataFrame) -> pd.DataFrame:
    """Indexed chunks + distinct source files per document type."""
    g = (
        df.groupby("doc_type")
        .agg(distinct_files=("source", "nunique"), chunks=("source", "size"))
        .reset_index()
        .sort_values("chunks", ascending=False)
    )
    total = pd.DataFrame(
        [{
            "doc_type": "ВКУПНО",
            "distinct_files": df["source"].nunique(),
            "chunks": len(df),
        }]
    )
    out = pd.concat([g, total], ignore_index=True)
    out.columns = ["Тип документ", "Датотеки", "Фрагменти"]
    return out


def table2_chunking(df: pd.DataFrame) -> pd.DataFrame:
    cc = df["char_count"].dropna()
    optimal = ((cc >= 1000) & (cc <= 1500)).mean() * 100
    rows = [
        ("Излезни фрагменти (индексирани)", f"{len(df)}"),
        ("Просечна големина (карактери)", f"{cc.mean():.0f}"),
        ("Медијана големина (карактери)", f"{cc.median():.0f}"),
        ("Мин / Макс големина", f"{cc.min():.0f} / {cc.max():.0f}"),
        ("% во опсег 1000–1500", f"{optimal:.1f}%"),
        ("Фрагменти со код", f"{int(df['has_code'].sum())} ({df['has_code'].mean()*100:.1f}%)"),
        ("Фрагменти на ЧПП (атомски П&О)", f"{int((df['doc_type']=='faq').sum())}"),
    ]
    return pd.DataFrame(rows, columns=["Метрика", "Вредност"])


def table3_corpus(df: pd.DataFrame) -> pd.DataFrame:
    by_type = df.groupby("doc_type").size()
    by_lang = df.groupby("language").size()
    rows = [("Вкупно индексирани фрагменти", str(len(df)))]
    rows += [(f"  doc_type: {k}", str(int(v))) for k, v in by_type.sort_values(ascending=False).items()]
    rows += [(f"  јазик: {k}", str(int(v))) for k, v in by_lang.sort_values(ascending=False).items()]
    rows += [("Димензии на вградување", "768  (multilingual-e5-base)")]
    return pd.DataFrame(rows, columns=["Метрика", "Вредност"])


def figures(df: pd.DataFrame) -> None:
    set_theme()
    # Fig: chunks by doc_type
    by_type = df.groupby("doc_type").size().sort_values(ascending=False).reset_index(name="chunks")
    fig, ax = plt.subplots(figsize=(8, 5))
    sns.barplot(by_type, x="chunks", y="doc_type", ax=ax, hue="doc_type", legend=False)
    ax.set_title("Индексирани фрагменти по тип документ")
    ax.set_xlabel("Фрагменти")
    ax.set_ylabel("")
    for c in ax.containers:
        ax.bar_label(c, padding=3, fontsize=10)
    save_fig(fig, "fig_corpus_by_type")

    # Fig: chunk-size distribution
    fig, ax = plt.subplots(figsize=(8, 5))
    sns.histplot(df["char_count"].dropna(), bins=30, ax=ax, color="#4472c4")
    ax.axvspan(1000, 1500, color="#70ad47", alpha=0.15, label="опсег 1000–1500")
    ax.set_title("Распределба на големина на фрагменти")
    ax.set_xlabel("Карактери по фрагмент")
    ax.set_ylabel("Број фрагменти")
    ax.legend()
    save_fig(fig, "fig_chunk_size_dist")


def main() -> None:
    df = load_metadata()
    print(f"Live ChromaDB collection '{CHROMA_COLLECTION}': {len(df)} chunks")
    save_table(table1_by_type(df), "table1_extraction_by_type")
    save_table(table2_chunking(df), "table2_chunking_stats")
    save_table(table3_corpus(df), "table3_final_corpus")
    figures(df)


if __name__ == "__main__":
    main()
