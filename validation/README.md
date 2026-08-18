# Thesis validation suite

Every script here turns **real data from this repo** into thesis tables + seaborn
figures. Nothing invents numbers. Each script writes three things into
`outputs/`: a printed table, a `.csv`, a `.md` (paste-ready for Word), and a
`.png` (300 DPI) where a figure applies.

Run each from **inside this folder** (`cd validation`) or with `python validation/<script>.py`
from the repo root.

## Runs NOW (reads existing data — no API calls)

| Script | Thesis output | Source |
|---|---|---|
| `corpus_stats.py` | Tables 1–3 + 2 figs | **live ChromaDB** metadata (1127 chunks) |
| `routing.py` | Table 4 + fig | `evaluation/results/*_routing_eval.json` (n=30) |
| `baseline_9q.py` | Table 5 (n=9) + fig | `*_baseline_comparison.json` + `*_llm_judge.json` |
| `latency.py` | Table 6 (+ by-model) + fig | `queries.db` metrics |
| `usage.py` | Table 8 + fig | `queries.db` (labelled dev/test telemetry) |
| `multimodel_table.py` | Table 7 + fig | `queries.db` multi-model sweep (auto-scored) |

```bash
cd validation
python corpus_stats.py
python routing.py
python baseline_9q.py
python latency.py
python usage.py
python multimodel_table.py
```

## Runs LATER (you trigger — needs API budget, resumable)

The n=30 hand-graded RAG-vs-baseline result (the one that fixes the "n=9 too
small" weakness):

```bash
# 1. generate the grading sheet
python validation/grade_manual30.py --template

# 2. collect 60 answers (Gemini RAG + Gemini baseline), resumable.
#    Re-run if a rate limit interrupts it; filled rows are skipped.
python validation/collect_headtohead.py --dry-run     # preview
python validation/collect_headtohead.py               # real

# 3. open manual_inputs/grading_manual30.csv, read both answers per row,
#    fill: rag_correct/base_correct (✓/~/✗), rag_halluc/base_halluc (1/0),
#    winner (rag/base/tie). Save.

# 4. produce n=30 tables + figures
python validation/grade_manual30.py
```

The full multi-model sweep (all models × 30, auto-scored → Table 7) uses your
existing collector, then re-run the reader:

```bash
python -m evaluation.scripts.run_multi_model_comparison      # all 30, all models
python validation/multimodel_table.py                        # re-read + score
```

## ⚠ Draft numbers that the real data contradicts

Found while building this — fix these in the thesis from the `outputs/` tables:

| Draft claim | Real value (source) |
|---|---|
| 1.100 chunks, avg 1.746 chars | **1127 chunks, avg 1713** (ChromaDB) |
| chunking 57.3% in optimal band | **24.2%** (ChromaDB) |
| hybrid routing **94%** @ **201 ms** | **100%**, median **0 ms** / mean 1282 ms (n=30) |
| RAG vs baseline (n=9) 0.707/0.717, 67%, 4.22/3.44, 2/6 | **matches** — these were real |
| Table 8 "real student usage" | **dev/test telemetry only** — student usage needs the user study (future work) |

## Notes

- `outputs/` and `manual_inputs/` are generated; safe to delete and regenerate
  (except `grading_manual30.csv` once you've entered grades — that's your work).
- Latency from `queries.db` is polluted by slow free-tier models (one model
  medians 136 s). Use the **by-model** table; cite Groq-70B / Gemini rows.
