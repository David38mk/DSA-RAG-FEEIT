# 1. Scope of the multi-model comparison (Gemini vs Groq)

Date: 2026-06-10
Status: Accepted

## Context

The thesis includes an automatic multi-model comparison (Table 7) that sends the
*same* retrieved context and prompt to several LLMs and scores their answers, so
the only variable is the model. The original sweep targeted six models across
three providers (Groq ×3, Gemini ×1, OpenRouter ×2). Collecting the data on free
API tiers exposed three problems:

- **OpenRouter `:free`** returned HTTP 429 on essentially every call (shared
  ~50/day + ~20/min caps, plus independent upstream-provider throttling),
  yielding zero usable answers.
- **Groq `mixtral-8x7b-32768`** is decommissioned and returns HTTP 400 on every
  call — it can never produce an answer.
- **Groq `llama-3.1-8b-instant`** on the free tier has a 6,000 tokens-per-minute
  limit, but a single manual-30 request (7 context chunks + prompt + 4,096
  `max_tokens`) is ~14,700 tokens. Long-context questions therefore 413
  permanently; the 8b can only answer questions whose retrieved context is small.

The generators also swallowed API exceptions and returned them as answer text,
so failures had been logged as `success=1` (see
`evaluation/scripts/run_multi_model_comparison.py` history); that is fixed
separately (junk detection + `--resume`).

## Decision

The comparison is scoped to **three models on two providers**:
`gemini-2.5-flash`, `llama-3.3-70b-versatile`, `llama-3.1-8b-instant`.

- **OpenRouter and mixtral are dropped** from the benchmark's model set. The live
  system still supports OpenRouter as a provider; this is only the experiment.
- **The 8b is kept with partial coverage.** Its free-tier TPM ceiling is reported
  as a finding rather than worked around. Reducing context for the 8b only was
  rejected because it would break the "same context to every model" invariant the
  comparison depends on.
- **Metric semantics:** success% is computed over *attempts* (so the 8b's TPM
  failures are visible); coverage and latency are computed over *successful
  answers only* (so "couldn't answer" is not conflated with "answered badly").
- **One canonical run.** Results are scored from a single `run_id` (`f487dd21`,
  resumed to fill gaps). `multimodel_table.py` filters to that run; earlier runs
  used different question sets and would double-count overlapping questions.

## Consequences

- The 8b appears with a lower N than the other two models. This asymmetry is
  intentional and is itself a result (small model + free tier = capacity limit),
  not a data-collection failure.
- A reproduction needs only Gemini + Groq keys; no funded OpenRouter account.
- Coverage under-rates models that correctly issue a **grounded refusal** (see
  CONTEXT.md): such an answer is a success but contains none of the answer-key
  terms. Coverage is a proxy for answered questions, not a refusal verdict.

## Alternatives considered

- **Run the 8b locally via Ollama** for full coverage — rejected for now: a local
  inference stack makes its latency column non-comparable to the cloud models,
  and it costs scarce disk.
- **Drop the 8b entirely (1-v-1 Gemini vs Groq-70b)** — rejected: loses the
  small-vs-large dimension the partial result still illustrates.
- **Fund Groq Dev tier / OpenRouter credits** — out of scope for a free-tier,
  reproducible thesis setup.
