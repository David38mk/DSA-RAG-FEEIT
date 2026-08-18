# -*- coding: utf-8 -*-
"""
Qualitative end-to-end demonstration: run the REAL system on a representative
sample of queries and record desired answer vs. the system's actual answer.

This is the "system in action" evidence — distinct from the aggregate metrics
in Ch. 7. Ten queries span all six categories (T technical, A administrative,
D domain-adjacent, M mixed, L Latin-script Macedonian, X out-of-scope) so the
table shows the assistant answering correctly AND correctly declining /
disclaiming when it should.

Answers are produced by the production path (hybrid_search -> GroqGenerator,
llama-3.3-70b-versatile) — nothing is hand-written.

Outputs:
  validation/outputs/qualitative_demo.json        (full answers)
  validation/outputs/table_qualitative_demo.md    (abridged, paste-ready)

Usage (from repo root):  python -m evaluation.scripts.run_qualitative_demo
"""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from src.vectorstore.vector_store_manager import VectorStoreManager
from src.retrieval.hybrid_smart_retriever import HybridSmartRetriever
from src.llm.groq_generator import GroqGenerator
from evaluation.scripts._keys import load_groq_api_key

DATASET = REPO_ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"
OUT_DIR = REPO_ROOT / "validation" / "outputs"
COLLECTION = "dsa_rag_test"
GENERATOR_MODEL = "llama-3.3-70b-versatile"
SAMPLE_IDS = [1, 6, 9, 12, 13, 15, 20, 25, 27, 30]   # 2T 3A 1D 1M 2L 1X
ABRIDGE = 380


def abridge(text):
    t = " ".join((text or "").split())
    return t if len(t) <= ABRIDGE else t[:ABRIDGE].rstrip() + " …[скратено]"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    load_groq_api_key()
    queries = {q["id"]: q for q in json.loads(DATASET.read_text(encoding="utf-8"))}

    vsm = VectorStoreManager(collection_name=COLLECTION)
    vsm.create_collection(reset=False)
    retriever = HybridSmartRetriever(vsm)
    generator = GroqGenerator(model_name=GENERATOR_MODEL)

    rows = []
    for qid in SAMPLE_IDS:
        q = queries[qid]
        try:
            res = retriever.hybrid_search(q["question"], n_results=15)
            routing = res.get("routing", {})
            intent = routing.get("intent", "?")
            lang = routing.get("language", q.get("language", "mk"))
            out = generator.generate(q["question"], res["results"],
                                     language=lang, max_tokens=4096,
                                     conversation_history="")
            answer = out["answer"]
            top_type = res["results"][0]["metadata"].get("doc_type") if res["results"] else None
        except Exception as e:
            intent = lang = top_type = None
            answer = f"[ГРЕШКА: {e}]"
        rows.append({
            "id": qid, "category": q["category"], "question": q["question"],
            "expected_intent": q["expected_intent"], "routed_intent": intent,
            "detected_language": lang, "expected_language": q["expected_response_language"],
            "desired": q["key_facts"], "system_answer": answer,
            "top_source_type": top_type,
        })
        print(f"Q{qid:2d} [{q['category']}] intent={intent} lang={lang} "
              f"-> {abridge(answer)[:90]}")

    (OUT_DIR / "qualitative_demo.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_table(rows)
    print(f"\nwrote: validation/outputs/qualitative_demo.json + table_qualitative_demo.md")


def _write_table(rows):
    cat_name = {"T": "Технички", "A": "Админ.", "D": "Домен-сродно",
                "M": "Мешано", "L": "Латиница-МК", "X": "Вон-опфат"}
    L = ["**Табела X.** Квалитативна демонстрација: посакуван наспроти "
         "вистински одговор на системот (примерок од 10 барања, абридж.).\n",
         "| # | Кат. | Прашање | Посакувано (клучни факти) | Одговор на системот | Намера |",
         "|---|---|---|---|---|---|"]
    for r in rows:
        q = r["question"].replace("|", "\\|")
        desired = "; ".join(r["desired"]).replace("|", "\\|")
        desired = abridge(desired)
        ans = abridge(r["system_answer"]).replace("|", "\\|").replace("\n", " ")
        L.append(f"| {r['id']} | {cat_name.get(r['category'], r['category'])} | {q} "
                 f"| {desired} | {ans} | {r['routed_intent']} |")
    (OUT_DIR / "table_qualitative_demo.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
