"""
Collect the 60 head-to-head answers for the manual-30 hand grading.

For each of the 30 questions, produces TWO answers from the SAME generator
(default Gemini 2.5-flash — proven reliable, high free-tier quota):

  RAG      : full pipeline (retrieval + generation with course context)
  baseline : same generator, SAME query, context = []  (retrieval removed)

Isolating ONLY the presence of retrieved context makes this a clean ablation:
any quality difference is attributable to retrieval, not to a different model
or a different system prompt. Answers are written into the grading CSV
(answer columns), which you then grade by hand.

RESUMABLE: rows whose rag_answer is already filled are skipped, so a run
interrupted by a rate limit can be re-run to finish the rest.

Usage (from repo root):
    python validation/collect_headtohead.py --dry-run
    python validation/collect_headtohead.py
    python validation/collect_headtohead.py --questions 1,2,3
    python validation/collect_headtohead.py --provider groq   # uses llama-3.3-70b
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

from common import MANUAL_DIR, ROOT, load_json, is_bad_answer

sys.path.insert(0, str(ROOT))

ANSWER_KEY = ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"
CSV_PATH = MANUAL_DIR / "grading_manual30.csv"
DELAY_S = {"gemini": 5, "groq": 30}  # groq free tier ~12k tokens/min -> space calls out (30s avoids per-minute 429s)

# Neutral baseline system prompt — NO RAG rules, NO "answer only from context".
# Mirrors run_baseline_comparison.py so the n=30 baseline matches the n=9 one.
# The fair baseline = same model, the raw question, free to answer from its own
# knowledge (so it can hallucinate course facts — which is the whole point).
BASELINE_SYSTEM = {
    "mk": "Ти си асистент за курсот Податочни Структури и Анализа на Алгоритми. Одговори на македонски.",
    "en": "You are an assistant for the Data Structures and Algorithms course. Answer in English.",
}


def baseline_generate(provider: str, gen, query: str, language: str) -> str:
    """No-retrieval baseline: same model, minimal neutral prompt, raw question,
    NO context and NONE of the RAG system-prompt rules. Returns the answer text,
    or 'Error generating response: ...' on failure (caught by is_bad_answer)."""
    system = BASELINE_SYSTEM.get(language, BASELINE_SYSTEM["en"])
    try:
        if provider == "groq":
            resp = gen.client.chat.completions.create(
                model=gen.model_name,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": query}],
                temperature=0.3, max_tokens=512, top_p=0.9, stream=False,
            )
            return resp.choices[0].message.content
        # gemini
        resp = gen._client.models.generate_content(
            model=gen.model_name,
            contents=query,
            config=gen._types.GenerateContentConfig(
                system_instruction=system, temperature=0.3,
                max_output_tokens=512, top_p=0.9),
        )
        return resp.text
    except Exception as e:
        return f"Error generating response: {e}"


def ensure_csv() -> pd.DataFrame:
    if CSV_PATH.exists():
        return pd.read_csv(CSV_PATH, dtype=str).fillna("")
    # build a fresh template inline (mirror grade_manual30.make_template)
    key = load_json(ANSWER_KEY)
    cols = ["id", "category", "language", "question", "rag_answer", "baseline_answer",
            "rag_correct", "base_correct", "rag_halluc", "base_halluc",
            "rag_lang_ok", "base_lang_ok", "winner", "notes"]
    df = pd.DataFrame([{**{c: "" for c in cols},
                        "id": q["id"], "category": q.get("category"),
                        "language": q.get("language"), "question": q.get("question")}
                       for q in key])
    return df


def build(provider: str):
    # load API keys from D:\API_KEYS\ into os.environ (same loader the other
    # evaluation scripts use) BEFORE constructing any generator/retriever.
    from evaluation.scripts._keys import load_all_available_keys
    keys = load_all_available_keys()

    from src.vectorstore.vector_store_manager import VectorStoreManager
    from src.retrieval.hybrid_smart_retriever import HybridSmartRetriever
    from src.llm.rag_pipeline import RAGPipeline

    vsm = VectorStoreManager(collection_name="dsa_rag_test")
    vsm.create_collection(reset=False)
    retriever = HybridSmartRetriever(vsm)

    if provider == "groq":
        from src.llm.groq_generator import GroqGenerator
        gen = GroqGenerator(model_name="llama-3.3-70b-versatile",
                            api_key=keys.get("GROQ_API_KEY"))
    else:
        from src.llm.gemini_generator import GeminiGenerator
        gen = GeminiGenerator(model_name="gemini-2.5-flash",
                              api_key=keys.get("GEMINI_API_KEY"))

    pipeline = RAGPipeline(vsm, retriever, gen)
    return pipeline, gen


def answer_text(d: dict) -> str:
    return (d or {}).get("answer") or (d or {}).get("text") or ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["gemini", "groq"], default="groq")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--questions", help="comma-separated ids, e.g. 1,5,10")
    args = ap.parse_args()

    key = {q["id"]: q for q in load_json(ANSWER_KEY)}
    df = ensure_csv()
    if "id" in df.columns:
        df["id"] = df["id"].astype(str)

    wanted = None
    if args.questions:
        wanted = {s.strip() for s in args.questions.split(",")}

    def needs(row) -> bool:
        # a row needs work if EITHER answer is missing or an API failure
        return is_bad_answer(row.get("rag_answer", "")) or is_bad_answer(row.get("baseline_answer", ""))

    todo = []
    for idx, row in df.iterrows():
        qid = str(row["id"])
        if wanted and qid not in wanted:
            continue
        if not needs(row):
            continue  # both answers already good -> skip
        todo.append((idx, qid))

    print(f"provider={args.provider}  to collect: {len(todo)} questions"
          + ("  [DRY RUN]" if args.dry_run else ""))
    if args.dry_run or not todo:
        for _, qid in todo:
            print(f"  would collect Q{qid}: {key[int(qid)]['question'][:60]}")
        return

    pipeline, gen = build(args.provider)
    delay = DELAY_S.get(args.provider, 5)

    for n, (idx, qid) in enumerate(todo, 1):
        q = key[int(qid)]
        lang = q.get("expected_response_language", q.get("language", "mk"))
        question = q["question"]

        cur_rag = str(df.at[idx, "rag_answer"] or "")
        cur_base = str(df.at[idx, "baseline_answer"] or "")
        need_rag = is_bad_answer(cur_rag)
        need_base = is_bad_answer(cur_base)
        print(f"[{n}/{len(todo)}] Q{qid} ({lang}) "
              f"[{'RAG' if need_rag else '·'}/{'BASE' if need_base else '·'}]: {question[:50]}")

        # RAG: full pipeline (retrieval + RAG system prompt + real context).
        rag_a = cur_rag
        if need_rag:
            rag_a = answer_text(pipeline.query(question, n_results=7, language=lang))
            time.sleep(delay)

        # Baseline: neutral prompt, no retrieval — fair comparison.
        base_a = cur_base
        if need_base:
            base_a = baseline_generate(args.provider, gen, question, lang)
            time.sleep(delay)

        # Persist only when BOTH are real; otherwise leave the bad one blank
        # so the next run retries it. Never store error text.
        if is_bad_answer(rag_a) or is_bad_answer(base_a):
            why = []
            if is_bad_answer(rag_a):
                why.append("RAG " + rag_a[:50])
            if is_bad_answer(base_a):
                why.append("baseline " + base_a[:50])
            print(f"    ! skipped (will retry): {' | '.join(why)}")
            continue

        df.at[idx, "rag_answer"] = rag_a
        df.at[idx, "baseline_answer"] = base_a
        df.to_csv(CSV_PATH, index=False, encoding="utf-8")  # save after each (crash-safe)
        print(f"    ok  (RAG {len(rag_a)} ch / baseline {len(base_a)} ch)")

    print(f"\nDone. Answers in {CSV_PATH.relative_to(ROOT)}")
    print("Next: open it, read both answers per row, fill the grade columns,")
    print("then run:  python validation/grade_manual30.py")


if __name__ == "__main__":
    main()
