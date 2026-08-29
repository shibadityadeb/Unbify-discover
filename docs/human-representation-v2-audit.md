# Human Representation V2 — Audit

Verified from code after PR #5 (human intelligence). Dated 2026-08-24,
Alembic 0016, sig_v2, dims_v1, sem_v1.

## A. Semantic representation before V2

- **No global user embedding** — correct; none was wanted.
- **Evidence embeddings**: none. Free text reached constructs only through
  LLM candidate-evidence extraction (off in tests → no semantic path at all
  without the LLM). **GAP — closed.**
- **Construct embeddings**: none. Constructs had versioned plain-language
  anchors (dimensions.py pos/neg phrases + fragments) that were never used
  semantically. **GAP — closed** by reusing those exact anchors.
- **Semantic similarity in decisions**: yes, online — capability overlap
  (matcher), posting-cluster reach, emerging-cluster alignment. Provider:
  LiteLLM embeddings via `app/llm/embeddings.py` (the provider abstraction:
  settings-driven model, deterministic cache key = model + normalized text,
  Postgres cache, circuit breaker, lexical fallback everywhere). Version
  stored per cache row. Reproducible.
- **Person↔opportunity whole-surface similarity**: none. **GAP — closed.**

## B. Construct representation

Had: interpretable belief, uncertainty (confidence/variance/diversity),
evidence counts and source mix, contradiction state, ontology version.
Lacked: a semantic surface. Now each construct's versioned anchors
(positive AND negative neighborhoods) are a scoring target (`app/semantics.py`,
sem_v1) — support and conflict are computed separately, so "independence"
language is not confused with "isolation".

## C. Opportunity representation

The canonical catalog (`Opportunity`) already carried structured features —
pathway type, dim-level preferred/prerequisite features, disqualifiers,
capital/risk/time-to-value, AI-leverage and differentiation scores — but the
intelligence pipeline never touched it (generative-only, by owner decision).
Generated candidates were normalized (`_clean`) but carried no origin.
**GAP — closed**: hybrid retrieval (§18) merges catalog rows whose dim
preferences the MEASURED journey state supports (confidence-weighted, hard
filters + intent gate applied) into the same candidate set, tagged
`origin: canonical:<id>` vs `generated`, ranked by the same pipeline.

## D. Matching

Structured fit, constraints (disposition + intent gates), uncertainty
(coverage renormalization), market evidence, and explainability were real.
Semantic similarity participated only inside capability fit. **GAP — closed**:
`semanticFit` is now a tenth ranking component — calibrated centroid
similarity between the person's semantic surface (stated capabilities +
measured leanings) and the opportunity's (title + required capabilities) —
coverage-flagged so it is honestly unscored when embeddings are away, never
faked.

## What V2 added (files)

- `app/semantics.py` — construct anchors from the versioned taxonomy,
  support/conflict scoring (embedding + lexical fallback), candidate
  evidence capped at weight 0.35, person/opportunity semantic surfaces,
  calibrated semantic fit.
- `app/orchestrator.py` — free text now yields semantic candidate evidence
  through the SAME `apply_evidence` engine, deduped against dims the LLM
  extractor already claimed for that response (no double-counting), source
  `semantic_inference`.
- `app/knowledge.py` — `semantic_inference` is the lowest reliability tier
  (0.35) in the versioned source-reliability config.
- `app/intelligence/ranker.py` — `semanticFit` component (weight 0.07,
  weights re-sum to 1.0, coverage-aware).
- `app/intelligence/candidates.py` — hybrid canonical retrieval with the
  intent hard-gate; `origin` on every candidate.
- `app/intelligence/pipeline.py` — semantic-fit vectors batched with the
  existing embedding call; `origin` shipped on every recommendation.

## Fusion (§9) — deliberately ONE engine

There is no parallel semantic fusion path. Semantic readings become
candidate evidence for `signals.apply_evidence` (sig_v2), which already
implements the fusion contract: source-reliability weighting, repeat
discounting, diversity, recency, contradiction preservation, correction
precedence. Semantic evidence is therefore automatically: weaker than
structured sources (weight cap), discounted when it echoes, visible in every
construct's source mix, and beaten by corrections — all test-proven.

## Answers to the §41 final tests

1–12: **YES** — each backed by a named test in
`tests/test_semantic_representation.py`, the adversarial-LLM test
(`test_llm_lies_never_reach_authoritative_state`), and the existing
no-LLM suite configuration. Notably: semantic evidence alone cannot
manufacture a contradiction or confidence (weight cap + repeat discount);
hard constraints (entrepreneurial intent) block a semantically perfect
catalog path; generated and canonical candidates pass one pipeline.

## Honest limitations

- **No accuracy claim.** Semantic fit is coverage-flagged and weighted 0.07;
  whether it improves recommendation quality is unmeasured until embedding-
  on cohorts run (§34 evaluation needs the provider live and labeled cases —
  the baseline-vs-hybrid comparison harness is future work).
- Evidence embeddings are computed transiently for scoring (cached at the
  provider layer), not persisted per evidence row — a deliberate §31 choice
  to avoid vector duplication; revisit if semantic retrieval over past
  evidence becomes a product need.
- The lexical anchor fallback is intentionally conservative (higher delta
  threshold); with embeddings enabled the semantic layer sees more than the
  tests exercise.
