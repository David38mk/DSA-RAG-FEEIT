"""
Multi-model comparison on the 30-question manual test set.

Retrieves context ONCE per question, then sends the SAME chunks to every
configured model — so the only variable between rows is the model itself.

Results land in data/logs/queries.db under a shared run_id. Query with:

    SELECT question, model, total_time_ms, status, answer
    FROM query_log
    WHERE session_id IN (
        SELECT session_id FROM sessions WHERE metadata LIKE '%<run_id>%'
    )
    ORDER BY question, model;

Or use the convenience query printed at the end of the run.

Usage:
    python -m evaluation.scripts.run_multi_model_comparison
    python -m evaluation.scripts.run_multi_model_comparison --dry-run
    python -m evaluation.scripts.run_multi_model_comparison --questions 1,5,10
"""

import argparse
import json
import time
import traceback
import uuid
from pathlib import Path

from evaluation.scripts._keys import load_all_available_keys
from src.llm.gemini_generator import GeminiGenerator
from src.llm.groq_generator import GroqGenerator
from src.llm.openai_compatible_generator import OpenAICompatibleGenerator
from src.retrieval.enhanced_language_detector import EnhancedLanguageDetector
from src.retrieval.hybrid_smart_retriever import HybridSmartRetriever
from src.telemetry.query_logger import QueryLogger
from src.vectorstore.vector_store_manager import VectorStoreManager

TEST_SET_PATH = Path("evaluation/datasets/manual_test_30_answers.json")
DB_PATH = "data/logs/queries.db"

# Seconds to wait between calls to the same provider to stay within rate limits.
# Groq free tier: ~30 req/min for 70B, ~30 req/min for 8B (separate buckets).
# Gemini free tier: 15 req/min. OpenRouter: no hard cap but be polite.
INTER_CALL_DELAY = {
    "groq": 3,
    "gemini": 5,
    "openrouter": 4,
}

# The generators (groq/gemini/openai_compatible) SWALLOW API exceptions and
# return them as text instead of raising — so an "answer" beginning with these
# markers is a disguised failure (rate limit, denied, timeout), NOT a response.
# It must be logged success=False, never counted as OK.
ERROR_ANSWER_MARKERS = (
    "Error generating response:",
    "Error: max retries",
)


def is_junk_answer(answer) -> bool:
    """True if the answer is empty or a swallowed API error masquerading as text."""
    if answer is None:
        return True
    stripped = answer.strip()
    if not stripped:
        return True
    return any(stripped.startswith(m) for m in ERROR_ANSWER_MARKERS)


# A failure is PERMANENT when retrying cannot help: the request is structurally
# too big for the tier (413 / "request too large" — a single call exceeds the
# per-minute token budget, fixed by the question's context size) or the model is
# gone (400 decommissioned). Transient failures (429 rate limit, 503, quota) ARE
# retried by a later resume; permanent ones are settled so resume can converge.
PERMANENT_FAILURE_MARKERS = ("error code: 413", "request too large", "decommissioned")


def is_permanent_failure(text) -> bool:
    t = str(text or "").lower()
    return any(m in t for m in PERMANENT_FAILURE_MARKERS)


def load_resume_state(db_path: str, run_id: str) -> tuple[dict, set, set]:
    """
    For an existing run_id, return:
      - label_to_session: {model_label: existing session_id}  — reuse, don't duplicate
      - settled: set of (question, model_label) that need no retry — either a GOOD
        answer OR a PERMANENT failure (413/decommissioned: retry can't help)
      - permafail: subset of `settled` that is permanently failed, for reporting

    so a resumed run reuses the same sessions, fills only the transiently-failed
    and unattempted cells, and actually converges (no infinite retry of 8b TPM).
    """
    import sqlite3

    label_to_session: dict = {}
    sid_to_label: dict = {}
    good: set = set()
    permafail: set = set()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        for row in conn.execute("SELECT session_id, metadata FROM sessions"):
            try:
                meta = json.loads(row["metadata"] or "{}")
            except json.JSONDecodeError:
                continue
            if meta.get("run_id") == run_id and meta.get("model"):
                label = meta["model"]
                label_to_session.setdefault(label, row["session_id"])
                sid_to_label[row["session_id"]] = label

        if sid_to_label:
            placeholders = ",".join("?" * len(sid_to_label))
            rows = conn.execute(
                f"""
                SELECT q.question, q.session_id, r.answer, r.success, r.error
                FROM responses r
                JOIN queries q ON q.query_id = r.query_id
                WHERE q.session_id IN ({placeholders})
                """,
                tuple(sid_to_label.keys()),
            )
            for row in rows:
                label = sid_to_label.get(row["session_id"])
                if not label:
                    continue
                cell = (row["question"], label)
                if row["success"] and not is_junk_answer(row["answer"]):
                    good.add(cell)
                elif is_permanent_failure(row["answer"]) or is_permanent_failure(row["error"]):
                    permafail.add(cell)
    finally:
        conn.close()

    # A cell with any good answer is good even if it also failed earlier.
    permafail -= good
    settled = good | permafail
    return label_to_session, settled, permafail


def build_generators(keys: dict) -> list[dict]:
    """
    Returns a list of dicts:
        {"label": str, "provider": str, "generator": BaseGenerator}

    Only includes providers whose API key is available.
    """
    generators = []

    if "GROQ_API_KEY" in keys:
        for label, model in [
            ("Groq / llama-3.3-70b", "llama-3.3-70b-versatile"),
            ("Groq / llama-3.1-8b",  "llama-3.1-8b-instant"),
            # mixtral-8x7b-32768 decommissioned by Groq (returns 400) — removed 2026-06-10
        ]:
            generators.append({
                "label": label,
                "provider": "groq",
                "generator": GroqGenerator(model_name=model, api_key=keys["GROQ_API_KEY"]),
            })

    if "GEMINI_API_KEY" in keys:
        generators.append({
            "label": "Gemini / gemini-2.5-flash",
            "provider": "gemini",
            "generator": GeminiGenerator(model_name="gemini-2.5-flash", api_key=keys["GEMINI_API_KEY"]),
        })

    # OpenRouter dropped from the comparison (2026-06-10): its :free models
    # returned 429 on every call (shared ~50/day + 20/min cap, upstream throttle),
    # contributing zero usable answers. The system still supports OpenRouter as a
    # provider — this is only the benchmark's model set. Re-add via
    # OpenAICompatibleGenerator.for_openrouter() if a funded key becomes available.

    return generators


def retrieve_once(retriever: HybridSmartRetriever, question: str, n_results: int = 7) -> dict:
    """Run hybrid search and return the full results dict."""
    return retriever.hybrid_search(question, n_results=n_results)


def run(dry_run: bool = False, question_filter: list[int] | None = None,
        resume_run_id: str | None = None) -> None:
    print("\n=== Multi-Model Comparison Run ===")

    # ── Load test set ──────────────────────────────────────────────────────────
    questions = json.loads(TEST_SET_PATH.read_text(encoding="utf-8"))
    if question_filter:
        questions = [q for q in questions if q["id"] in question_filter]
    print(f"Loaded {len(questions)} questions from {TEST_SET_PATH.name}")

    # ── API keys ───────────────────────────────────────────────────────────────
    keys = load_all_available_keys()
    print(f"Available providers: {list(keys.keys())}")

    # ── Retriever (shared across all models) ───────────────────────────────────
    print("Initialising vector store and retriever …")
    vsm = VectorStoreManager(collection_name="dsa_rag_test")
    vsm.create_collection(reset=False)
    retriever = HybridSmartRetriever(vsm)
    lang_detector = EnhancedLanguageDetector()
    print("Retriever ready.")

    # ── Generators ────────────────────────────────────────────────────────────
    generators = build_generators(keys)
    if not generators:
        print("No generators available — check API keys in D:\\API_KEYS\\")
        return
    print(f"Models to test: {[g['label'] for g in generators]}")

    if dry_run:
        print("\n[DRY RUN] Stopping before API calls.")
        return

    # ── Logging ────────────────────────────────────────────────────────────────
    logger = QueryLogger(db_path=DB_PATH, app_version="multi-model-comparison")

    if resume_run_id:
        run_id = resume_run_id
        label_to_session, completed, permafail = load_resume_state(DB_PATH, run_id)
        print(f"Resuming run {run_id}: {len(completed)} cells settled "
              f"({len(completed) - len(permafail)} good, {len(permafail)} permanent-fail "
              f"e.g. 8b TPM) — skipping those, retrying only transient/unattempted.")
    else:
        run_id = str(uuid.uuid4())[:8]          # short ID for easy reference
        label_to_session, completed = {}, set()

    # One session per model, all tagged with the same run_id so you can join them.
    # On resume, reuse the existing session per model instead of creating a duplicate.
    sessions = {}
    for g in generators:
        existing = label_to_session.get(g["label"])
        if existing:
            sessions[g["label"]] = existing
        else:
            sessions[g["label"]] = logger.start_session(metadata={
                "run_id": run_id,
                "run_type": "multi_model_comparison",
                "test_set": TEST_SET_PATH.name,
                "model": g["label"],
            })

    print(f"\nRun ID: {run_id}  (use this to filter results in the DB)\n")

    # ── Stats tracking ─────────────────────────────────────────────────────────
    stats = {g["label"]: {"ok": 0, "error": 0, "skipped": 0, "total_ms": 0} for g in generators}

    # ── Main loop ──────────────────────────────────────────────────────────────
    total = len(questions) * len(generators)
    call_n = 0

    for q in questions:
        qid     = q["id"]
        question = q["question"]
        category = q["category"]

        print(f"\n── Q{qid:02d} [{category}] {question[:70]}")

        # Resume: skip (question, model) pairs already saved as good answers.
        pending = []
        for g in generators:
            if (question, g["label"]) in completed:
                stats[g["label"]]["skipped"] += 1
            else:
                pending.append(g)
        if not pending:
            print(f"  ↩ all {len(generators)} models already done — skipping question")
            continue

        # Detect language once
        language, _, _ = lang_detector.detect_language(question)

        # ── Retrieve ONCE ──────────────────────────────────────────────────────
        t0 = time.perf_counter()
        try:
            retrieval = retrieve_once(retriever, question, n_results=7)
            chunks    = retrieval.get("results", [])
            routing   = retrieval.get("routing", {})
        except Exception as exc:
            print(f"  ✗ Retrieval failed: {exc}")
            chunks  = []
            routing = {}
        retrieval_ms = int((time.perf_counter() - t0) * 1000)

        intent            = routing.get("intent")
        intent_confidence = routing.get("intent_confidence")
        routing_method    = routing.get("classification_method")

        print(f"  Retrieval: {retrieval_ms}ms  intent={intent}  chunks={len(chunks)}")

        # ── Generate with each model using the same chunks ─────────────────────
        last_provider = None
        for g in pending:
            call_n += 1
            label     = g["label"]
            provider  = g["provider"]
            gen       = g["generator"]
            sid       = sessions[label]

            # Rate-limit delay when switching to the same provider consecutively
            if last_provider == provider:
                delay = INTER_CALL_DELAY.get(provider, 3)
                time.sleep(delay)
            last_provider = provider

            print(f"  [{call_n}/{total}] {label} …", end=" ", flush=True)

            # Log query row
            query_id = logger.log_query(
                question=question,
                language=language,
                intent=intent,
                intent_confidence=intent_confidence,
                routing_method=routing_method,
                n_results=len(chunks),
                session_id=sid,
            )

            t_gen = time.perf_counter()
            try:
                result = gen.generate(
                    question,
                    chunks,
                    language=language,
                    max_tokens=4096,
                )
                gen_ms   = int((time.perf_counter() - t_gen) * 1000)
                total_ms = retrieval_ms + gen_ms
                answer   = result["answer"]

                if is_junk_answer(answer):
                    # Disguised API failure (rate limit / denied / timeout / empty)
                    # the generator swallowed and returned as text. Record as error.
                    logger.log_response(
                        query_id=query_id,
                        answer=None,
                        sources=[],
                        model=label,
                        success=False,
                        error=(answer or "empty answer"),
                    )
                    logger.log_metrics(
                        query_id=query_id,
                        retrieval_time_ms=retrieval_ms,
                        generation_time_ms=gen_ms,
                        total_time_ms=total_ms,
                    )
                    stats[label]["error"] += 1
                    snippet = (answer or "empty").strip().replace("\n", " ")[:50]
                    print(f"✗  junk/denied: {snippet}")
                else:
                    logger.log_response(
                        query_id=query_id,
                        answer=answer,
                        sources=result.get("sources", []),
                        model=result.get("model", label),
                        success=True,
                    )
                    logger.log_metrics(
                        query_id=query_id,
                        retrieval_time_ms=retrieval_ms,
                        generation_time_ms=gen_ms,
                        total_time_ms=total_ms,
                    )
                    stats[label]["ok"]       += 1
                    stats[label]["total_ms"] += total_ms
                    print(f"✓  {gen_ms}ms")

            except Exception as exc:
                gen_ms = int((time.perf_counter() - t_gen) * 1000)
                logger.log_response(
                    query_id=query_id,
                    answer=None,
                    sources=[],
                    model=label,
                    success=False,
                    error=str(exc),
                )
                logger.log_metrics(
                    query_id=query_id,
                    retrieval_time_ms=retrieval_ms,
                    generation_time_ms=gen_ms,
                    total_time_ms=retrieval_ms + gen_ms,
                )
                stats[label]["error"] += 1
                print(f"✗  {exc}")

    # ── End sessions ──────────────────────────────────────────────────────────
    for g in generators:
        logger.end_session(sessions[g["label"]])

    # ── Summary ───────────────────────────────────────────────────────────────
    print("\n\n=== Summary ===")
    print(f"{'Model':<40} {'OK':>4} {'Err':>4} {'Skip':>5} {'Avg ms':>8}")
    print("-" * 66)
    for label, s in stats.items():
        avg = s["total_ms"] // s["ok"] if s["ok"] else 0
        print(f"{label:<40} {s['ok']:>4} {s['error']:>4} {s['skipped']:>5} {avg:>8}")

    print(f"\nRun ID: {run_id}")
    print("\nDB query to compare all models on this run:")
    print(f"""
    SELECT
        q.question,
        r.model,
        m.retrieval_time_ms,
        m.generation_time_ms,
        m.total_time_ms,
        CASE r.success WHEN 1 THEN 'ok' ELSE 'error' END AS status,
        r.answer
    FROM queries q
    JOIN sessions  s ON s.session_id = q.session_id
    JOIN responses r ON r.query_id   = q.query_id
    JOIN metrics   m ON m.query_id   = q.query_id
    WHERE s.metadata LIKE '%{run_id}%'
    ORDER BY q.question, r.model;
    """)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="Initialise everything but skip API calls")
    parser.add_argument("--questions", type=str, default=None,
                        help="Comma-separated question IDs to run, e.g. 1,5,10")
    parser.add_argument("--resume", type=str, default=None, metavar="RUN_ID",
                        help="Resume an existing run_id: reuse its sessions and skip "
                             "(question, model) pairs already saved as good answers")
    args = parser.parse_args()

    q_filter = None
    if args.questions:
        q_filter = [int(x.strip()) for x in args.questions.split(",")]

    run(dry_run=args.dry_run, question_filter=q_filter, resume_run_id=args.resume)
