# -*- coding: utf-8 -*-
"""
Retrieval-quality evaluation (the missing axis): does the retriever surface the
answer-bearing chunks, and does the hybrid design beat pure semantic search?

Compares two retrieval conditions on the 30-query primary set:
  * SEMANTIC : pure dense search (vsm.search, no metadata)            = baseline
  * HYBRID   : intent-filtered + metadata-boosted re-ranking          = production
               (mirrors HybridSmartRetriever.hybrid_search; the metadata filter
                is driven by the GOLD intent so this isolates retrieval quality
                from routing, which is evaluated separately in Ch. 7.2 at 100%).

Relevance is a PROXY: a chunk is "answer-bearing" if it contains >=2 salient
terms drawn from the query's `key_facts` (meta-instructions like "Should decline"
are stripped). This is a heuristic, not gold IR labels — see the write-up caveat.

Metrics (at k, in-scope categories T/A/L/M; D/X are out-of-corpus by design):
  Recall@k          fraction of queries with >=1 answer-bearing chunk in top-k
  Context coverage  mean fraction of salient terms present in the union of top-k
  MRR               mean reciprocal rank of the first answer-bearing chunk
  Partition prec.   fraction of top-k chunks in the gold-intent corpus partition

Outputs (one table, one figure, one JSON):
  validation/outputs/table_retrieval_eval.md
  validation/outputs/fig_retrieval_eval.png  (+ .pdf)
  evaluation/results/<stamp>_retrieval_eval.json

Usage (from repo root):
  python -m evaluation.scripts.run_retrieval_eval
"""

import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from src.vectorstore.vector_store_manager import VectorStoreManager

DATASET = REPO_ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"
RESULTS_DIR = REPO_ROOT / "evaluation" / "results"
OUT_DIR = REPO_ROOT / "validation" / "outputs"
COLLECTION = "dsa_rag_test"            # the populated collection (1.127 chunks)
KS = [1, 3, 5, 7, 10]
PRIMARY_K = 7
REL_THRESHOLD = 2                      # >=2 salient terms => chunk is answer-bearing
IN_SCOPE = {"T", "A", "L", "M"}        # D / X have no in-corpus answer by design
TECH_TYPES = {"lecture_slides", "supplementary_slides", "textbook"}

STOP = set("""
the a an of to and is are in for with on as by or be it that this from at into not no
can you do does how what when where which who why your our their its has have will may
two each both only without per via they them then than also more most much may
на и е за во од се со што или кои кога каде кој која дека да не ни ли го ја ги му ние
секој секоја сите еден една едно или како што кои овие оваа ова при кон без околу
""".split())

TOKEN = re.compile(r"[0-9]+|[A-Za-zА-Яа-яЃЅЈЉЊЌЏѓѕјљњќџ]+")
META = ("language", "should", "system", "good answer", "covered", "cross",
        "tests", "lecture #", "лекција", "материјалите", "disclaimer", "decline",
        "must be in", "should not", "not invent", "outside", "general knowledge",
        "general cs", "answer must", "primary test")


def tokens(text: str):
    return [t for t in TOKEN.findall((text or "").lower())
            if (len(t) >= 3 or t.isdigit()) and t not in STOP]


def salient_terms(key_facts):
    """Content terms a relevant chunk should contain (meta-instructions removed)."""
    out = set()
    for fact in key_facts:
        low = fact.lower().strip()
        if any(low.startswith(m) or m in low for m in META):
            continue
        out.update(tokens(fact))
    return out


def vsm_search(vsm, query, k, where=None):
    res = vsm.search(query, n_results=k, filter_metadata=where)
    return res["results"]


def support_filter():
    return {"$or": [{"is_faq": "True"}, {"is_admin": "True"}]}


def hybrid_rank(vsm, query, gold_intent, language, pool=20):
    """Replicate HybridSmartRetriever.hybrid_search with the gold intent."""
    if gold_intent == "SUPPORT":
        cand = vsm_search(vsm, query, pool, support_filter())
    elif gold_intent == "TECHNICAL":
        cand = vsm_search(vsm, query, pool, {"doc_type": {"$in": list(TECH_TYPES)}})
    else:  # MIXED -> no filter
        cand = vsm_search(vsm, query, pool, None)
    for r in cand:
        md = r["metadata"]; boost = 0.0
        if gold_intent == "SUPPORT" and (md.get("is_faq") == "True" or md.get("is_admin") == "True"):
            boost += 0.5
        elif gold_intent == "TECHNICAL" and md.get("doc_type") in TECH_TYPES:
            boost += 0.2
        if md.get("language") == language:
            boost += 0.1
        if gold_intent == "TECHNICAL" and md.get("has_code") == "True":
            boost += 0.15
        r["hybrid_score"] = 0.7 * r["similarity"] + 0.3 * boost
    cand.sort(key=lambda r: r["hybrid_score"], reverse=True)
    return cand


def in_partition(md, gold_intent):
    if gold_intent == "SUPPORT":
        return md.get("is_faq") == "True" or md.get("is_admin") == "True"
    if gold_intent == "TECHNICAL":
        return md.get("doc_type") in TECH_TYPES
    return None  # undefined for MIXED


def per_query_metrics(ranked, salient, gold_intent):
    chunk_terms = [set(tokens(r["text"])) for r in ranked]
    rel = [len(salient & ct) >= REL_THRESHOLD for ct in chunk_terms]
    out = {}
    for k in KS:
        topk = ranked[:k]
        out[f"recall@{k}"] = 1.0 if any(rel[:k]) else 0.0
        # Precision@k: share of the top-k that are answer-bearing (same >=2-term
        # proxy as recall) -> how much of the LLM's context budget is signal vs noise.
        denom = len(rel[:k])
        out[f"precision@{k}"] = (sum(rel[:k]) / denom) if denom else 0.0
        union = set().union(*chunk_terms[:k]) if topk else set()
        out[f"coverage@{k}"] = (len(salient & union) / len(salient)) if salient else None
    first = next((i + 1 for i, ok in enumerate(rel) if ok), None)
    out["rr"] = (1.0 / first) if first else 0.0
    parts = [in_partition(r["metadata"], gold_intent) for r in ranked[:PRIMARY_K]]
    parts = [p for p in parts if p is not None]
    out["partition_prec"] = (sum(parts) / len(parts)) if parts else None
    return out


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float("nan")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    queries = json.loads(DATASET.read_text(encoding="utf-8"))

    vsm = VectorStoreManager(collection_name=COLLECTION)
    vsm.create_collection(reset=False)

    per_query = []
    for q in queries:
        salient = salient_terms(q["key_facts"])
        gold = q["expected_intent"]
        lang = q.get("language", "mk")
        sem = vsm_search(vsm, q["question"], 20, None)
        hyb = hybrid_rank(vsm, q["question"], gold, lang)
        per_query.append({
            "id": q["id"], "category": q["category"], "intent": gold,
            "n_salient": len(salient),
            "semantic": per_query_metrics(sem, salient, gold),
            "hybrid": per_query_metrics(hyb, salient, gold),
        })

    # aggregate over in-scope queries that actually have salient terms
    scope = [r for r in per_query if r["category"] in IN_SCOPE and r["n_salient"] > 0]

    def agg(cond, key, rows):
        return mean([r[cond][key] for r in rows])

    summary = {"n_in_scope": len(scope)}
    for cond in ("semantic", "hybrid"):
        summary[cond] = {
            **{f"recall@{k}": agg(cond, f"recall@{k}", scope) for k in KS},
            "precision@7": agg(cond, "precision@7", scope),
            "coverage@7": agg(cond, "coverage@7", scope),
            "mrr": agg(cond, "rr", scope),
            "partition_prec@7": mean([r[cond]["partition_prec"]
                                      for r in scope if r["intent"] in ("SUPPORT", "TECHNICAL")]),
        }
    # break down by gold intent, where the hybrid filter has a defined target
    by_intent = {}
    for intent in ("SUPPORT", "TECHNICAL"):
        rows = [r for r in scope if r["intent"] == intent]
        if not rows:
            continue
        by_intent[intent] = {"n": len(rows)}
        for cond in ("semantic", "hybrid"):
            by_intent[intent][cond] = {
                "recall@7": agg(cond, "recall@7", rows),
                "precision@7": agg(cond, "precision@7", rows),
                "coverage@7": agg(cond, "coverage@7", rows),
                "partition_prec@7": mean([r[cond]["partition_prec"] for r in rows
                                          if r[cond]["partition_prec"] is not None]),
                "mrr": agg(cond, "rr", rows),
            }

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    payload = {"timestamp": stamp, "collection": COLLECTION, "k": PRIMARY_K,
               "rel_threshold": REL_THRESHOLD, "summary": summary,
               "by_intent": by_intent, "per_query": per_query}
    json_path = RESULTS_DIR / f"{stamp}_retrieval_eval.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    _write_table(summary, by_intent)
    _write_figure(summary, by_intent)

    print(f"in-scope queries: {len(scope)}")
    for cond in ("semantic", "hybrid"):
        s = summary[cond]
        print(f"  {cond:9s} succ@1={s['recall@1']:.2f} recall@7={s['recall@7']:.2f} "
              f"prec@7={s['precision@7']:.2f} cover@7={s['coverage@7']:.2f} "
              f"MRR={s['mrr']:.2f} partPrec@7={s['partition_prec@7']:.2f}")
    print(f"wrote: {json_path.relative_to(REPO_ROOT)}")


def _write_table(summary, by_intent):
    s, h = summary["semantic"], summary["hybrid"]
    L = []
    L.append("**Табела X.** Квалитет на пребарувањето: семантичко наспроти "
             "хибридно (примарно множество, во-опсег категории T/A/L/M, k=7).\n")
    L.append(f"| Метрика | Семантичко | Хибридно |  |")
    L.append("|---|---|---|---|")
    L.append(f"| Успех@1 (релевантен прв резултат) | {s['recall@1']:.2f} | {h['recall@1']:.2f} | |")
    L.append(f"| Recall@7 (одговор-носечки фрагмент во топ-7) | {s['recall@7']:.2f} | {h['recall@7']:.2f} | |")
    L.append(f"| Прецизност@7 (удел одговор-носечки во топ-7) | {s['precision@7']:.2f} | {h['precision@7']:.2f} | |")
    L.append(f"| Покриеност на термини@7 | {s['coverage@7']:.2f} | {h['coverage@7']:.2f} | |")
    L.append(f"| MRR (прв релевантен фрагмент) | {s['mrr']:.2f} | {h['mrr']:.2f} | |")
    L.append(f"| Прецизност на партиција@7 | {s['partition_prec@7']:.2f} | {h['partition_prec@7']:.2f} | |")
    L.append("")
    L.append("**По намера** (таму каде хибридниот филтер има дефинирана целна партиција)\n")
    L.append("| Намера | Метрика | Семантичко | Хибридно |")
    L.append("|---|---|---|---|")
    label = {"SUPPORT": "SUPPORT (админ.)", "TECHNICAL": "TECHNICAL"}
    for intent, v in by_intent.items():
        n = v["n"]
        L.append(f"| {label.get(intent, intent)} (n={n}) | Прецизност на партиција@7 "
                 f"| {v['semantic']['partition_prec@7']:.2f} | {v['hybrid']['partition_prec@7']:.2f} |")
        L.append(f"|  | Прецизност@7 | {v['semantic']['precision@7']:.2f} | {v['hybrid']['precision@7']:.2f} |")
        L.append(f"|  | Покриеност@7 | {v['semantic']['coverage@7']:.2f} | {v['hybrid']['coverage@7']:.2f} |")
        L.append(f"|  | Recall@7 | {v['semantic']['recall@7']:.2f} | {v['hybrid']['recall@7']:.2f} |")
    (OUT_DIR / "table_retrieval_eval.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def _write_figure(summary, by_intent):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "DejaVu Sans"
    metrics = [("partition_prec@7", "Партиција@7"), ("precision@7", "Прецизност@7"),
               ("coverage@7", "Покриеност@7"), ("recall@7", "Recall@7")]
    titles = {"SUPPORT": "SUPPORT (административни)", "TECHNICAL": "TECHNICAL (технички)"}
    intents = [i for i in ("SUPPORT", "TECHNICAL") if i in by_intent]
    fig, axes = plt.subplots(1, len(intents), figsize=(12.5, 4.8), sharey=True)
    if len(intents) == 1:
        axes = [axes]
    for ax, intent in zip(axes, intents):
        sem = [by_intent[intent]["semantic"][m] for m, _ in metrics]
        hyb = [by_intent[intent]["hybrid"][m] for m, _ in metrics]
        x = range(len(metrics)); w = 0.38
        b1 = ax.bar([i - w / 2 for i in x], sem, w, label="Семантичко", color="#9DB8D6", edgecolor="#2E6DA4")
        b2 = ax.bar([i + w / 2 for i in x], hyb, w, label="Хибридно", color="#CFE6DD", edgecolor="#3C7A6B")
        ax.set_title(f"{titles[intent]}  (n={by_intent[intent]['n']})", fontsize=11)
        ax.set_xticks(list(x)); ax.set_xticklabels([lbl for _, lbl in metrics])
        ax.set_ylim(0, 1.08); ax.grid(axis="y", alpha=0.3)
        for bars in (b1, b2):
            for b in bars:
                ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.02,
                        f"{b.get_height():.2f}", ha="center", va="bottom", fontsize=8)
    axes[0].set_ylabel("Резултат")
    axes[-1].legend(loc="lower right")
    fig.suptitle("Квалитет на пребарувањето по намера: семантичко наспроти хибридно", fontsize=12)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(OUT_DIR / f"fig_retrieval_eval.{ext}", dpi=200, bbox_inches="tight", facecolor="white")


if __name__ == "__main__":
    main()
