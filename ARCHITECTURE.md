# System Architecture — DSA-RAG-FEEIT (under the hood)

This document explains **how the system actually works at runtime**, mechanism by mechanism: how text becomes chunks, how chunks become vectors, how ChromaDB stores and searches those vectors, how a query is routed and scored, and how the final answer is generated. It is a companion to `WORKFLOW.md` (which is a chronological *build log*) — this file is the *operating manual*.

Every claim below is tied to a file and, where useful, a line. Where the code does something subtle, surprising, or arguably wrong, there is a **⚠ Sharp edge** note — these matter for the thesis Limitations/Discussion sections.

---

## 0. The 10,000-foot view

The system is a **two-stage retrieval-augmented generation (RAG)** pipeline:

```
  OFFLINE (build once)                         ONLINE (per query)
  ────────────────────                         ──────────────────
  raw PDFs / DOCX                              user types a question
        │                                              │
   extract text                                 detect language (mk/en)
        │                                              │
   classify each doc  ──► metadata             classify intent (rules→LLM)
        │                                              │
   chunk (type-aware)                          pick a ChromaDB metadata filter
        │                                              │
   embed (e5-base, 768-dim)                    embed query (same model)
        │                                              │
   write to ChromaDB  ◄───────────────────────  ChromaDB ANN search + filter
  (data/vectorstore/)                                  │
                                               hybrid re-rank (semantic+metadata)
                                                       │
                                               build prompt + call LLM (Groq/…)
                                                       │
                                               answer + sources → Streamlit
                                                       │
                                               log everything to SQLite
```

**Live entry point:** `ui/streamlit_app_v2.py`, launched by `launch_app.py`.
**Live retrieval brain:** `src/retrieval/hybrid_smart_retriever.py`.
**Live vector store:** `src/vectorstore/vector_store_manager.py`, collection `dsa_rag_test`, persisted under `data/vectorstore/` (~24 MB total: `chroma.sqlite3` ~21 MB + the HNSW segment directory).

### Live runtime call graph

```
streamlit_app_v2.py
  └─ initialize_pipeline(model_choice)            # @st.cache_resource
       ├─ get_retriever_stack()                   # @st.cache_resource, built ONCE
       │    ├─ VectorStoreManager("dsa_rag_test") # loads e5-base (~1.1 GB) onto CPU
       │    └─ HybridSmartRetriever(vsm)          # loads EnhancedLanguageDetector + LLMIntentClassifier
       ├─ GroqGenerator / GeminiGenerator / OpenAICompatibleGenerator
       └─ QueryLogger("data/logs/queries.db")
  └─ RAGPipeline(vsm, retriever, generator, logger)
       └─ .query(question, n_results=7, language=detected, use_hybrid=True, conversation_memory=…)
            ├─ retriever.hybrid_search(question, n_results=7)
            │    └─ route_query → vsm.search → ChromaDB
            └─ generator.generate(question, chunks, language, max_tokens=4096, conversation_history)
```

⚠ **Sharp edge — caching shape.** The heavy, model-independent stack (embedding model + ChromaDB + retriever) lives in `get_retriever_stack()` which is cached **with no arguments**, so it is built exactly once per process. Only the light, model-specific generator/logger live in `initialize_pipeline(model_choice)` which is keyed by model. This is deliberate: before the split, switching models in the dropdown reloaded the ~1.1 GB e5 embedder every time and leaked RAM/pagefile (`streamlit_app_v2.py:150-218`).

---

## 1. The corpus (what goes in)

**22 source files → 1,127 indexed chunks** (every count here verified against the live `dsa_rag_test` ChromaDB collection and the regenerated tables in `validation/outputs/`):

| `doc_type` | source files | chunks |
|---|---:|---:|
| `textbook` (English, ~738 pp.) | 1 | 730 |
| `supplementary_slides` (MK) | 9 | 204 |
| `lecture_slides` (MK) | 10 | 151 |
| `faq` (MK Q&A) | 1 | 41 |
| `administrative` (MK) | 1 | 1 |
| **total** | **22** | **1,127** |

By **chunk language** the index is **English-dominant**, not Macedonian-dominant: 756 `en`, 274 `mk`, 56 `mixed`, 41 `unknown`. The single 738-page English textbook explodes into 730 chunks (~65% of the index), while all the Macedonian slides together make ~355. The 41 FAQ chunks are stored as `language="unknown"` because FAQ pairs carry no `classification` block, so the metadata `language` defaults to `unknown` at load time (the FAQ parser's own `language="mk"` field is not propagated into ChromaDB — a minor metadata gap). Raw files live under `data/raw/mk/` and `data/raw/en/`; the intermediate per-page extraction (~1,565 documents) is merged down by the chunker (§4).

Raw files live under `data/raw/mk/` and `data/raw/en/`. Numbers are approximate — chunking intentionally *merges* documents, so chunk count < document count.

---

## 2. Ingestion & extraction — `src/ingestion/`

`load_all_documents.load_and_chunk_all()` is the offline orchestrator. It walks `data/raw/`, dispatches by file type, and produces a flat list of document dicts that each look roughly like:

```python
{"source": "PSAA_Auditoriski_05.pdf", "text": "...", "page_number": 5, "has_code": True}
```

- **`multi_format_extractor.py`** — PDF via **pypdf** (`from pypdf import PdfReader`, page-by-page; the successor to PyPDF2 — `requirements.txt` pins `pypdf`), DOCX via python-docx. Each PDF page becomes one document dict; this *page granularity* is what the chunker later merges back together.
- **`faq_parser.py`** — the FAQ DOCX is **not** treated as pages. It is split into individual emails/Q&A units (`_split_into_emails`, three fallback strategies: `Мејл N` markers → numbered list → triple-newline). Each unit is split into **question** and **answer** by finding the professor's greeting (`Здраво,` / `Поздрав,` — `_identify_qa`, line 113-149), because the professor always opens the reply that way. The result is a `combined_text` of the form `Прашање: … \n\n Одговор: …`. Each pair carries `language="mk"` hard-coded.

⚠ **Sharp edge — Q&A splitting is heuristic and brittle.** The split depends on the literal strings `Здраво,`/`Поздрав,`. If a future FAQ doc phrases replies differently, the parser falls back to "whole section is the answer, question guessed from the first `?`-sentence." Fine for the current corpus, a known fragility for new data.

---

## 3. Classification — where the metadata is *born* — `src/ingestion/document_classifier.py`

This is the single most important stage to understand, because **the metadata produced here is what every downstream filter and boost keys off**. The retriever's "metadata boost" (your original question) is built entirely from fields set here.

`classify_document(doc)` attaches a `classification` block to each document:

| Field | How it's decided | Used later for |
|---|---|---|
| `type` | filename pattern first (`_classify_by_filename`), content fallback (`_classify_by_content`). One of `lecture_slides`, `supplementary_slides`, `textbook`, `faq`, `administrative` | the ChromaDB `doc_type` filter + TECHNICAL boost |
| `domain` | static map from `type` (`academic_content`, `student_support`, …) | informational only |
| `language` | Cyrillic-ratio of the document text: `>0.6`→`mk`, `<0.2`→`en`, else `mixed` (`_detect_language`, line 153) | the `language` match boost (+0.1) |
| `has_code` | regex for `for(`/`while(`/`public class`/`{…}` (`_has_code`) | TECHNICAL `has_code` boost (+0.15) |
| `has_math`, `has_urls`, `has_lists`, `char_count`, `word_count` | regex/length heuristics | mostly informational |

⚠ **Sharp edge — two different language detectors exist.** The *document* language (this file, line 153) uses a plain Cyrillic ratio with a 0.6 threshold. The *query* language at runtime uses the much smarter `EnhancedLanguageDetector` (§6). They are not the same code and not the same thresholds. A document and a query about the same topic can therefore be labelled differently — which directly affects whether the `language`-match boost (+0.1) fires.

---

## 4. Chunking — `src/preprocessing/smart_chunker.py`

The chunker is **type-aware**: a different strategy per `doc_type`, all bounded by `target=1000 / max=1500 / min=300` characters.

- **Lecture / supplementary slides** (`_chunk_lecture_slides`): pages are sorted by page number and **greedily merged** into a chunk until adding the next page would exceed `max_size`. The merge decision (`_should_merge_pages`) is the clever part:
  - **Rule 1 — never split code:** if the current chunk has an *incomplete code block* (`_has_incomplete_code`: unbalanced `{}` / dangling `for(` / dangling method signature), force-merge the next page.
  - **Rule 2 — keep problem+solution together:** if the next page *starts with code* and the last page *looks like a problem* (`задача`/`problem`/`решение`…), merge.
  - **Rule 3/4 — absorb tiny pages:** merge if both pages are below `min_size`, or the running chunk is still under `min_size * 1.5`.
  - **Rule 5 — topical continuity:** extract 4+ char word-tokens from both pages, merge if **>30% Jaccard-style overlap** (`_continues_topic`, line 238). This is a cheap bag-of-words "same topic?" test.
  - Each resulting chunk records `has_code`, `char_count`, `pages` merged, and `complete_code` (was the code left balanced after merging).
- **FAQ** (`_chunk_faq`): **one Q&A pair → exactly one chunk.** No merging, no splitting. `type="faq_chunk"`. This atomicity is the whole point — it keeps a question physically next to its answer so the embedding represents the pair, not a fragment.
- **Administrative** (`_chunk_administrative`): header + content kept together, `type="admin_chunk"`.
- **Textbook** (`_chunk_textbook`): currently a near-passthrough — each page becomes one chunk, pages under `min_size` are dropped. (The docstring promises sliding-window paragraph awareness; the code does not yet do it.)

Output of this stage: a list of chunk dicts, each given `chunk_id = f"chunk_{i:04d}"` and a global `chunk_index`.

⚠ **Sharp edge — FAQ embedding dilution.** A long FAQ answer (the syllabus entry is ~1,575 chars) becomes one big chunk. A single 768-dim vector has to represent the *whole* entry, so the specific fact a student asks about (e.g. one grading threshold buried in a long answer) is "averaged out" and ranks lower than expected. This is the documented reason the SUPPORT path later widens its retrieval and boosts FAQ chunks (§7, §8).

---

## 5. Embedding — `intfloat/multilingual-e5-base`

### The model
- **`multilingual-e5-base`**, loaded via `sentence-transformers` onto **CPU** (`vector_store_manager.py:65`, `device="cpu"` set explicitly to dodge a PyTorch meta-tensor lazy-init crash).
- Output: **768-dimensional** dense float vectors, **L2-normalized** (`normalize_embeddings=True`, line 116/214).
- Multilingual → Macedonian and English text land in the **same** vector space, which is what makes cross-lingual retrieval work (an MK query can pull the EN textbook).

### The E5 prefix convention (important, easy to miss)
E5 models are **asymmetric**: they were trained with role prefixes and *require* them.
- Stored documents are embedded as `"passage: <text>"` (`_prepare_text_for_embedding`, line 95-104).
- Queries are embedded as `"query: <text>"` (`search`, line 209).

Skipping these prefixes, or mixing them up, measurably degrades retrieval quality — the model uses them to place queries and passages correctly relative to each other. The live `VectorStoreManager` does this correctly.

### What L2-normalization buys
After normalization every vector has length 1. For unit vectors, Euclidean distance and cosine similarity are monotonically related, so nearest-neighbour search by either gives the same ranking. This is why the code can later get away with treating distance as a similarity (with the caveat in §5-sharp-edge).

⚠ **Sharp edge — there are TWO embedding code paths, and one is dead.**
- **LIVE:** `VectorStoreManager._create_embeddings` (normalizes, CPU, correct prefixes). Used by the UI and by `rebuild_vectorstore.py`.
- **DEAD:** `src/embeddings/embedder.py` + `src/embeddings/build_index.py`. `build_index.py` imports `from src.vectorstore.chroma_store import ChromaStore` — **that module does not exist** in the repo, so this path cannot run. `embedder.py` is also simpler (no normalization, no `device="cpu"`). Treat `embeddings/` as legacy/abandoned; do **not** cite it as the production embedder in the thesis.

---

## 6. ChromaDB — how the vector store actually works — `src/vectorstore/vector_store_manager.py`

This section answers your literal question — *"how does Chroma actually work?"*

### What ChromaDB is
ChromaDB is an **embedded** vector database (no server; it runs in-process, like SQLite). It is initialized as a `PersistentClient` pointed at `data/vectorstore/` (`vector_store_manager.py:42`). On disk that directory holds:
- **`chroma.sqlite3`** — a SQLite file holding the documents (raw text), the metadata, the ids, and bookkeeping.
- **a UUID-named sub-directory** (e.g. `d24cd507-…/`) — the **HNSW index segment**: the binary approximate-nearest-neighbour graph for one collection.

### How vectors are stored
`load_chunks` (line 122-187) batches chunks (batch size 50–100), and for each batch calls:

```python
collection.add(ids=…, embeddings=…, documents=texts, metadatas=metadatas)
```

So ChromaDB stores **four parallel arrays**: the id, the 768-dim embedding, the original text (so it can be returned without re-reading source files), and a **flat metadata dict**.

The metadata dict is assembled at line 149-166 and this is the exact shape that the retriever later filters and boosts on:

```python
{
  "source": "...", "type": "lecture_chunk", "chunk_index": 0,
  "doc_type": "lecture_slides",          # from classification.type
  "domain": "academic_content",
  "language": "mk",                      # from classification.language
  "has_code": "True",                    # NOTE: a STRING, not a bool
  "char_count": 1234,
  "is_faq": "False",                     # STRING
  "is_admin": "False",                   # STRING
  # FAQ chunks also get: "question": "...first 500 chars..."
}
```

⚠ **Sharp edge — booleans are stored as the strings `"True"`/`"False"`.** ChromaDB metadata values must be flat scalars (str/int/float/bool). The code chooses to **stringify** the booleans (`str(...)`, line 160/164/165). That is why every downstream check is `== "True"` and not `is True`. If anyone ever writes `metadata["is_faq"] == True` it will silently always be False. This stringification is a real, load-bearing convention of the system.

### How search works (the ANN query)
`search(query, n_results, filter_metadata)` (line 190-244) does:

1. Prefix the query: `query_text = f"query: {query}"`.
2. Embed it with the **same** e5 model, normalized.
3. Call:
   ```python
   collection.query(
       query_embeddings=[vec],
       n_results=n,
       where=filter_metadata,          # ← metadata filter applied HERE, inside Chroma
       include=["documents","metadatas","distances"])
   ```
4. ChromaDB walks its **HNSW graph** to find the approximate `n` nearest stored vectors. HNSW (Hierarchical Navigable Small World) is a multi-layer proximity graph: search starts at a sparse top layer and greedily descends to denser layers, giving roughly O(log N) lookups instead of scanning all 1,127 vectors. It is *approximate* — extremely fast, occasionally not the exact top-k, which is an acceptable trade for this corpus size.
5. The `where` filter restricts candidates to those whose stored metadata matches (e.g. `doc_type ∈ {lecture_slides,…}`). This is **server-side filtering inside ChromaDB**, done *before* results come back — it is not the Python boost.
6. Each hit is reshaped into:
   ```python
   {"id", "text", "metadata", "distance", "similarity": 1 - distance}
   ```

### ⚠ Sharp edge — "similarity = 1 − distance" is not true cosine
The collection is created with **no `hnsw:space` set** (`create_collection`, line 87-90 passes only a `description`). ChromaDB's default space is **squared L2 (Euclidean)**, *not* cosine. For unit-normalized vectors, squared-L2 and cosine relate as:

```
distance = ‖q − d‖²  =  2 − 2·cos(q,d)        (for ‖q‖=‖d‖=1)
```

So `similarity = 1 − distance = 2·cos − 1`. Consequences:
- It is a **monotonic** function of cosine, so **ranking is still correct** — closer vectors still score higher. Retrieval order is fine.
- But the **absolute number is mislabeled.** It only equals cosine when cos = 1. When cosine drops below 0.5, `distance > 1` and the reported "similarity" goes **negative**. Reported numbers like "similarity 0.616" are therefore not cosine similarities and should not be quoted as such in the thesis. Either set `metadata={"hnsw:space":"cosine"}` at collection creation and rebuild, or relabel the metric honestly.

### Convenience filters
`search_by_type`, `search_faq_only`, `search_admin_only`, `search_with_code` are thin wrappers that pre-build a `where` dict. The hybrid retriever does **not** use these; it builds its own filters (§7).

---

## 7. Query time, step 1 — language detection — `src/retrieval/enhanced_language_detector.py`

When a query arrives, the **first** decision is language, because it determines the answer language and feeds the LLM intent prompt.

`EnhancedLanguageDetector.detect_language(text)` combines two signals:
1. **Cyrillic ratio** — `cyrillic / (cyrillic+latin)`.
2. **Macedonian word patterns** — **38** compiled regexes (across 6 categories: question words, common verbs, course terms, politeness forms, particles, and a later-added conjunction/pronoun group) covering both Cyrillic *and Latin transliterations* of common MK words (`dali`/`дали`, `kolku`, `ke`/`ќе`, `lab`, `ispit`, `poeni`, …, line 36-89). Note: the thesis text says "30" — it documents an earlier 5-category version; the live detector has since grown to 38.

Decision ladder (line 140-170):

| Condition | Result |
|---|---|
| Cyrillic ratio > 0.7 | `mk`, conf 0.95 |
| Cyrillic ratio < 0.1 **and** 0 MK words | `en`, conf 0.90 |
| Cyrillic ratio < 0.3 **and** ≥2 MK words | `mk` (Latin-script Macedonian — the key fix), conf 0.70–0.95 |
| 0.3 ≤ ratio ≤ 0.7 | `mixed`, conf 0.60 |
| exactly 1 MK word | `mk`, conf 0.55 |
| else | `mk`, conf 0.50 (conservative default for a Macedonian university) |

**The headline problem this solves:** a query like `Dali ke imame lab?` is 0% Cyrillic, so a naive detector calls it English and routes it to English technical docs — wrong. The word-pattern layer catches `dali`, `ke`, `lab` and correctly labels it `mk`.

**`mixed` is collapsed to `mk` everywhere it matters.** Both the retriever (`detect_language`, `hybrid_smart_retriever.py:266`) and the UI (`streamlit_app_v2.py:141`) map `mixed → mk`. Rationale (CONTEXT.md): a Macedonian student dropping in an English technical term ("објасни binary search") is still a Macedonian speaker who wants a Macedonian answer. There is no separate "mixed" reply mode.

⚠ **Sharp edge — `'и'`/`'a'` are deliberately excluded** from the MK patterns (line 77-79) because they collide with English words; including them would over-fire `mk`. The conjunction set was expanded (`da`, `kako`, `ja`, `se`, `gi`, …) to fix Latin-MK queries that previously matched 0 words and fell through to English.

---

### 7b. Query time, step 1½ — transliterate romanized MK before embedding — `src/retrieval/transliterator.py`

Detection alone is not enough. e5-base was trained on Cyrillic Macedonian, so a correctly-detected Latin-script query such as `sto e greedy algoritam i daj primer` still embeds as low-signal Latin text and pulls generic English textbook pages (exercise index, bibliography, preface) ahead of the right slides. Measured on the 14 Cyrillic queries of the manual-30 set (`papers/ieas_merged/exp_translit.py`): mechanical romanization drops top-1 similarity 0.696 → 0.624, keeps only 47 % of the native top-7 and lowers partition precision 0.905 → 0.810; mapping back to Cyrillic restores the native ranking exactly.

`HybridSmartRetriever.prepare_query()` therefore runs the detector and, **only when `debug_info['method']` is `latin_macedonian_words` or `weak_macedonian_signal`**, hands `to_cyrillic(query)` to `vsm.search()`. Cyrillic, mixed-script and English queries pass through untouched. The transliteration is a digraph-first character table (`dzh zh ch sh gj kj lj nj dz`, then singles; informal `q→ќ`, `w→в`, `x→кс`, `y→ј`) with a `TECHNICAL_KEEP` exception list (`AVL`, `greedy`, `hash`, …) plus all-caps acronyms and camelCase identifiers left in Latin. The **original** query is what the intent rules see, what the LLM prompt receives and what the logger stores; `results["routing"]` carries `search_query` and `transliterated: bool` so the UI/eval can show what was actually embedded.

⚠ **Sharp edge — `rag_pipeline.query(use_routing=False)` bypasses this** and calls `vsm.search(question)` raw; so does the retrieval-eval script's `semantic` arm (by design: it measures the un-conditioned baseline).

## 8. Query time, step 2 — intent routing — `src/retrieval/hybrid_smart_retriever.py`

Intent decides **which slice of the corpus** to search. Three intents: `TECHNICAL`, `SUPPORT`, `MIXED`.

### Two classifiers, one hybrid policy
**Rule-based** (`detect_intent_rules`, line 135-168): counts regex matches against two keyword banks (SUPPORT: `дали`, `испит`, `поени`, `рок`, `проект`…; TECHNICAL: `алгоритам`, `complexity`, `дрво`, `sorting`, `hash`, `recursion`…). Confidence = `matches_for_winner / total_matches`. If two intents both fire and confidence < 0.7, it returns `MIXED`. If nothing matches, it defaults to `TECHNICAL` at confidence 0.5. Cost: ~1 ms, deterministic.

**LLM-based** (`detect_intent_llm` → `src/retrieval/llm_intent_classifier.py`): a Groq call (model **`llama-3.1-8b-instant`**, *not* 70B — chosen because binary TECHNICAL/SUPPORT is easy and the small model is on a separate rate-limit bucket, `llm_intent_classifier.py:32`). Temperature 0.1, `max_tokens=300`, returns strict JSON `{intent, confidence, reasoning, alternative_intent}`. The prompt is language-specific and few-shot (3 worked examples, line 166-249). Robust JSON parsing strips ```` ```json ```` fences and has a keyword fallback (line 251-303). Cost: ~300–500 ms.

**Hybrid policy** (`detect_intent_hybrid`, line 205-259):
```
run rules (fast)
if rules_confidence ≥ 0.8  →  trust rules        (FAST PATH, no LLM)
else                       →  ask the LLM         (SLOW PATH)
                              record whether the LLM confirmed or overrode rules
```
This is the whole point of "hybrid": pay for the LLM **only** on the ~ambiguous minority of queries, keeping average latency low while recovering the accuracy the rules miss on SUPPORT questions.

### Intent → ChromaDB filter (this is where metadata becomes a hard gate)
`route_query` (line 275-339) turns intent into a `where` filter and calls `vsm.search`:

- **SUPPORT** → `where = {"$or": [{"is_faq":"True"}, {"is_admin":"True"}]}`, and fetch **`min(n_results*2, 20)`** chunks (adaptive widening — see CONTEXT.md "Adaptive retrieval"; FAQ entries are tiny so extra context is cheap, and the answering entry may not rank first among 41 entries).
- **TECHNICAL** → `where = {"doc_type": {"$in": ["lecture_slides","supplementary_slides","textbook"]}}`, fetch `n_results`.
- **MIXED** → **no filter**, fetch `n_results` across everything.

It then attaches a `routing` block (intent, confidence, language, strategy, method, debug) to the results — this is what the logger records and the UI can display.

---

## 9. Query time, step 3 — hybrid scoring & re-ranking — `hybrid_search()`

This is your original question, now in full context. `hybrid_search` (line 341-383) is a **post-retrieval re-ranking** layer. It does **not** touch ChromaDB beyond the search `route_query` already ran.

Sequence:
1. `semantic_results = route_query(query, n_results*2)` — over-fetch a wide candidate pool (with the intent filter already applied inside Chroma).
2. Reuse the intent/language already resolved (deliberately — re-detecting would fire a *second* LLM call and could disagree, line 345-353).
3. For each candidate, compute a `metadata_score` from **stored metadata** (the same strings ChromaDB returned):

   | Signal | Condition | Points |
   |---|---|---|
   | FAQ/Admin match | intent=SUPPORT and (`is_faq`=="True" or `is_admin`=="True") | **+0.5** |
   | Technical-doc match | intent=TECHNICAL and `doc_type` ∈ {lecture/supp/textbook} | **+0.2** |
   | Language match | chunk `language` == query language | **+0.1** |
   | Has code | intent=TECHNICAL and `has_code`=="True" | **+0.15** |

4. Blend with the semantic score:
   ```python
   hybrid_score = semantic_weight * similarity + (1 - semantic_weight) * metadata_score
                = 0.7 * similarity        + 0.3 * metadata_score      (default weight)
   result["metadata_boost"] = metadata_score      # stored for display/debug
   ```
5. Re-sort by `hybrid_score` descending, then trim to the final count: `min(n_results*2, 20)` for SUPPORT (keep the wide context), `n_results` otherwise.

So **`metadata_boost` is the metadata component of the score, computed in Python after retrieval — it is *not* a ChromaDB feature.** ChromaDB *stores* the metadata and *hard-filters* on it; the *boost* is application-layer re-ranking.

### ⚠ Sharp edge — the big intent-match boosts mostly cancel out
Because `route_query` already **hard-filtered** by intent, every surviving candidate on the filtered paths *already* satisfies the intent-match condition:
- On the **SUPPORT** path every chunk is FAQ/admin → every chunk gets the same **+0.5** → it's a **constant offset that does not change ranking**.
- On the **TECHNICAL** path every chunk has a matching `doc_type` → every chunk gets the same **+0.2** → again a **no-op for ranking**.

The only boosts that actually *re-order* results within a filtered set are the ones that **vary per chunk**:
- **language match (+0.1)** on any path,
- **has_code (+0.15)** on the TECHNICAL path.

For **MIXED** (no filter) all boosts genuinely vary and do real work. **Take-away for the thesis:** the effective re-ranking power of the metadata boost is much smaller than the nominal 0.3 weight suggests, because the largest terms are redundant with the pre-filter. A cleaner design would either drop the hard filter and let the boost steer, or boost on *different* signals than the filter already enforces.

### ⚠ Sharp edge — score-space mismatch
`similarity` lives in the mislabeled L2-derived space (§6) — for good hits it sits around ~0.4–0.7 and can go negative for poor ones. `metadata_score` is a small additive value (0.0–0.6). The 0.7/0.3 blend mixes a quasi-cosine quantity with a hand-tuned point system; the constants are empirical, not calibrated. It works for the demo, but the weights are not principled and should be presented as tuned heuristics.

---

## 10. Generation — `src/llm/` (`rag_pipeline.py`, `prompts.py`, `groq_generator.py` + siblings)

### Orchestration — `RAGPipeline.query()` (`rag_pipeline.py:14-139`)
1. **Retrieve.** If `use_routing and use_hybrid and retriever has hybrid_search` → `hybrid_search()`, else `route_query()`, else raw `vsm.search()`. (The UI always passes `use_hybrid=True` with `n_results=7`, so the live path is `hybrid_search`.)
2. **Log the query** once routing metadata is known (`logger.log_query`).
3. **Build conversation history** if a `ConversationMemory` is supplied (`format_for_prompt`, last 3 turns).
4. **Generate**: `generator.generate(question, results["results"], language, max_tokens=4096, conversation_history)`.
5. **Log response + metrics**, push the turn into conversation memory, return a dict the UI renders.
6. On any exception, log a failure row and return a graceful `"Error: …"` answer.

⚠ **Sharp edge — `max_tokens=4096` is hard-coded here** (`rag_pipeline.py:67`) and is the *single* place that controls output length for **all** providers, because every generator forwards the parameter. It was raised 512→1024→2048→4096 because full Java implementations + Big-O proofs were being truncated. Budget impact: a Groq-70B query can reach ~6,500 tokens, so the free-tier 100K/day cap allows only ~15–25 full queries/day.

### The prompt — `prompts.py`
**Unified across all providers** (this is a thesis-fairness fix: previously each generator had a slightly different prompt, which confounded cross-provider comparison). Two functions:
- `get_system_prompt(language)` — the assistant's persona and **10 rules**. The load-bearing ones: rule 1 "answer primarily from the provided context"; rule 4 "for **administrative** questions answer **only** if it's in the context" (anti-hallucination on policy); rule 5 "don't invent dates/rules"; **rule 6 "for code requests, ALWAYS provide a Java implementation from general DSA knowledge even if materials only cover the concept theoretically, and clearly flag it as general knowledge."** Rule 6 exists because the model used to *refuse* to write AVL code, mis-reading "answer from materials only" as "cannot answer."
- `build_user_prompt(query, chunks, language, history)` — assembles the actual user turn:
  ```
  [optional history block — explicitly states required answer language]
  Контекст од курсот:
  [Извор 1: <source>]\n<chunk text>\n
  [Извор 2: …]
  …
  Прашање на студентот: <query>
  <instruction to answer in MK/EN, refuse if not in context>
  ```
  Each retrieved chunk is injected verbatim, labelled by its `source`. **This is the "augmented" in RAG** — the retrieved chunks become the model's grounding context.

⚠ **Sharp edge — language is reasserted in three places** (system prompt rule 7, the history block header, and the user-prompt closing line) because a Macedonian history block was overriding an English system prompt and making the model answer in the wrong language mid-conversation.

### The generators — `groq_generator.py`, `gemini_generator.py`, `openai_compatible_generator.py`
All inherit `BaseGenerator` and expose the same `generate(...) -> {answer, sources, model, provider, …}` contract, so `RAGPipeline` is provider-agnostic. `GroqGenerator` calls `client.chat.completions.create(temperature=0.3, top_p=0.9, max_tokens=…)`. `sources` are the **de-duplicated `source` filenames** of the chunks that were fed in (`_extract_sources`, line 88) — i.e. the UI shows which course files the answer drew on.

⚠ **Sharp edge — generators swallow API errors as fake-success text.** On exception, `GroqGenerator.generate` returns `answer = f"Error generating response: {e}"` inside a normal-looking result dict (line 75-76). To the pipeline this looks like a successful generation. This is why the evaluation harness needed an `is_junk_answer` filter and a purge script — otherwise rate-limit errors get scored as if they were real answers. Keep this in mind for any Results table.

---

## 11. Conversation memory — `src/llm/conversation_memory.py`

A **sliding window** of the last `max_turns=10` `(query, answer, language)` tuples, held per Streamlit session in `st.session_state`. `format_for_prompt(n=3)` renders the last 3 turns as a `Студент: … / Асистент: …` transcript that is prepended to the user prompt so the LLM can resolve anaphora ("how do they work?", "и таа?").

**Deliberate design decision (thesis defense note, stated in the module docstring):** the system does **not** rewrite the *retrieval* query with prior-turn topics. The reasoning: a wrong topic guess would shift the query embedding off-target and hurt retrieval, whereas a capable LLM can resolve the reference natively if simply *given* the prior turns. So memory influences **generation**, not **retrieval**. Cleared by the UI's "Исчисти разговор" button.

---

## 12. Telemetry — `src/telemetry/query_logger.py`, `create_views.py`

A `QueryLogger` writes to SQLite at `data/logs/queries.db` with four tables — `sessions`, `queries`, `responses`, `metrics` — wired through three calls inside `RAGPipeline.query()`: `log_query` (question, language, intent, confidence, routing method, n_results), `log_response` (answer, sources, model, ok/error), `log_metrics` (retrieval/generation/total ms, tokens). `create_views.py` adds a `query_log` view that full-joins all four into one flat, human-readable table (`SELECT * FROM query_log WHERE status='error'`, etc.). This is the data source for the thesis Results section and was the tool that diagnosed the latency anomaly (a single slow `llm_fallback` retrieval of 40 s turned out to be the Groq daily token cap, not the classifier).

---

## 13. The UI & launch — `ui/streamlit_app_v2.py`, `launch_app.py`

- `launch_app.py` reads `GROQ_API_KEY` from `D:\API_KEYS\GROK_API_KEY.txt`, sets it in the environment, and runs Streamlit.
- The UI auto-initializes the pipeline on load (no button), auto-detects query language (§6), exposes a **model/provider dropdown** (Groq×2, Gemini, OpenRouter×2) and a "Хибридно пребарување" toggle, and renders a slate-dark academic theme.
- `_close_unclosed_fences()` (line 225) repairs LLM answers that contain an odd number of ```` ``` ```` fences, which otherwise swallow the source box HTML into a code block.
- Live call into the pipeline (line 368): `pipeline.query(prompt, n_results=7, language=detected_lang, use_hybrid=use_hybrid, conversation_memory=…)`.

---

## 14. End-to-end trace of one real query

Query: **`Колку поени треба за полагање?`** ("How many points to pass?")

1. **UI** detects language: Cyrillic ratio > 0.7 → `mk` (`EnhancedLanguageDetector`).
2. **Routing — rules:** matches SUPPORT keywords `поени`, `полагање` → likely confidence ≥ 0.8 → **fast path, no LLM call**.
3. **Filter:** intent=SUPPORT → ChromaDB `where = is_faq OR is_admin == "True"`, fetch `min(7*2,20)=14`.
4. **ChromaDB:** embeds `"query: Колку поени треба за полагање?"`, HNSW search over only FAQ/admin chunks, returns 14 hits with distances.
5. **Hybrid re-rank:** each FAQ chunk gets +0.5 (constant → no reorder), +0.1 if its `language=="mk"` (most do), so ranking is driven mainly by semantic similarity; the syllabus FAQ entry surfaces near the top.
6. **Generate:** top chunks injected into the MK prompt; rule 4 forces "answer only from context" for this administrative question; Groq-70B returns the grading threshold in Macedonian.
7. **Sources:** `Податоци_за_предметот.docx` / FAQ shown in the source box.
8. **Log:** one row across `queries`+`responses`+`metrics`; memory gains one turn.

---

## 15. Consolidated list of sharp edges (for Limitations / Discussion)

1. **Distance is squared-L2, not cosine** — `similarity = 1 − distance` is monotonic but mislabeled and can go negative; reported "similarity" values are not cosine. (`vector_store_manager.py:87, 240`)
2. **Metadata booleans are strings** `"True"`/`"False"`; all checks must be `== "True"`. (`vector_store_manager.py:160-165`)
3. **Intent-match boosts (+0.5/+0.2) are no-ops on the filtered paths** — redundant with the hard `where` filter; only +0.1 language and +0.15 has_code actually re-rank. (`hybrid_smart_retriever.py:357-374`)
4. **Hybrid weights (0.7/0.3) are tuned heuristics**, not calibrated, and blend two different score spaces.
5. **Dead embedding path** — `src/embeddings/build_index.py` imports a non-existent `chroma_store`; the real embedder is `VectorStoreManager`.
6. **Two different language detectors** (documents: plain Cyrillic ratio @0.6; queries: enhanced word-pattern) can disagree, affecting the language boost.
7. **Generators return API errors as fake-success text**, requiring `is_junk_answer` filtering downstream. (`groq_generator.py:75`)
8. **FAQ embedding dilution** — long FAQ answers in one chunk under-rank specific facts; mitigated (not solved) by SUPPORT-path widening + boost.
9. **No automated regression tests** — all testing is manual smoke scripts + eval runs (see `WORKFLOW.md` Testing philosophy).
10. **Free-tier token caps** dominate observed latency anomalies, not algorithmic cost.

---

*Generated as a runtime/architecture companion to `WORKFLOW.md`. Cross-check `file:line` references against current code before quoting verbatim in the thesis — the codebase is under active change.*
