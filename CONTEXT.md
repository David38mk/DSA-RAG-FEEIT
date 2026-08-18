# Context — DSA-RAG-FEEIT

Glossary for the multilingual RAG virtual teaching assistant for the Data
Structures & Analysis of Algorithms (ПСАА / PSAA) course at FEEIT. Terms only —
no implementation details.

## Query intent

Every incoming student query is classified into exactly one **intent**, which
decides where in the corpus the answer is sought:

- **TECHNICAL** — a question about DSA itself: data structures, algorithms,
  complexity, proofs, implementation. Answered from lecture slides and the
  textbook.
- **SUPPORT** — an administrative question about the course: exam dates,
  grading thresholds, lab rules, deadlines, policies. Answered **only** from the
  FAQ and course-information documents (never invented).
- **MIXED** — ambiguous, or genuinely both at once (e.g. "are AVL trees on the
  exam?"). Searched without an intent filter.

## Adaptive retrieval

The principle that a **SUPPORT** query surfaces *more* course-FAQ context to the
language model than a **TECHNICAL** query does. Rationale: the FAQ is a large set
of short, narrowly-scoped entries, so the single entry that answers a given
administrative question may not rank first; widening the context trades cheap
extra tokens (FAQ entries are tiny) for recall. Technical answers, by contrast,
concentrate in fewer, larger passages, so a narrower context suffices.

## Language variant

The assistant recognizes exactly **three** input variants and always replies in
the variant's base language:

- **Macedonian (Cyrillic)** — e.g. "Објасни рекурзија".
- **Macedonian (Latin / romanized)** — transliterated Macedonian, e.g.
  "objasni rekurzija", detected by Macedonian-specific lexical patterns.
- **English** — e.g. "Explain recursion".

A query that mixes Cyrillic Macedonian with embedded English (e.g. a Macedonian
question containing the term "binary search") is **treated as Macedonian** — the
student is a Macedonian speaker reaching for a foreign technical term, and the
answer is given in Macedonian. There is no separate "mixed" reply mode.

## Answer quality

A **grounded refusal** is a reply that correctly declines to answer because the
retrieved context does not contain the information (e.g. "I cannot answer this
from the provided course materials"). It is the *desired* behaviour for an
out-of-scope or unsupported question — distinct from a **good answer** (a
substantive, context-grounded reply) and from a **hallucination** (a confident
answer not supported by the context). A grounded refusal is a success, not a
failure.

Caveat for evaluation: the keyword-coverage proxy scores a grounded refusal near
zero (it contains none of the answer key's terms), so it *under*-rates a model
that correctly refuses. Coverage is a quality proxy for *answered* questions, not
a verdict on refusals.
