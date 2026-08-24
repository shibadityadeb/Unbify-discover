# Human Intelligence Audit

Traced from the live call graph after PR #3, not from documentation.
Dated 2026-08-24, Alembic 0016, signals sig_v2, ontology dims_v1.

## Verdict by capability

| Capability | Classification |
|---|---|
| Evidence intelligence | **GENUINELY INTELLIGENT ONLINE** |
| Latent human-state inference | **GENUINELY INTELLIGENT ONLINE** |
| Uncertainty | **GENUINELY INTELLIGENT ONLINE** |
| Contradiction reasoning | **GENUINELY INTELLIGENT ONLINE** (objects enriched in this change) |
| Semantic representation | **PARTIALLY INTELLIGENT** (embeddings online with lexical fallback; construct-level semantic matching only in free-text extraction) |
| Opportunity retrieval | **PARTIALLY INTELLIGENT** (generated from profile ∩ emerging market, deliberately not catalog-first — owner decision; ontology is reference/fallback) |
| Opportunity ranking | **GENUINELY INTELLIGENT ONLINE** |
| Market integration | **GENUINELY INTELLIGENT ONLINE** (honest arithmetic; sweeps deferred) |
| LLM synthesis | **CORRECTLY DOWNSTREAM** (proposes/explains; clamped and stripped at boundaries — adversarially tested) |
| Online adaptation | **GENUINELY INTELLIGENT ONLINE** (registry-backed policy; learning mediated by offline DR gate) |

Nothing audited is UNUSED or LLM-DEPENDENT for authoritative state.

## The per-arrow trace (live request)

| Arrow | File · function | Method | Kind | Hardcoded? | Provenance | Uncertainty |
|---|---|---|---|---|---|---|
| response → evidence | `orchestrator.submit_response` → per-type handlers | option/definition-declared dim effects; free text via LLM **candidate** evidence validated by the engine | deterministic (+LLM proposer) | interaction definitions are versioned catalog DATA, not code conditionals | interaction + definition ids | per-evidence weight |
| evidence → latent state | `signals.apply_evidence` (sig_v2) | weighted accumulation, repeat discounting 1/(1+0.5·r), diversity, recency | statistical | no | `sources`, `ontology_version`, ledger rows | confidence + variance + diversity |
| → uncertainty | same; `information_gain_estimate` | confidence = capped total weight; gain = 1 − confidence | statistical | no | — | first-class |
| → contradictions | `signals._detect_contradictions` | both-sides weight threshold; objects carry severity, both weights, source mix, detectedAt | statistical | threshold is versioned config | yes | severity |
| state → policy context | `policy.build_context` (ctx_v1) | info gain, thinnest dims, falsifiable band, overclaim risk, fatigue, contradiction readiness | statistical | weights = `policy_value_v1` config | feature_version logged per decision | drives selection |
| context → action | `policy_loader.active` → ServingBandit or baseline | LinUCB inference / ε-greedy value function | ML / statistical | no | policy_version + true propensity per decision | UCB bonus |
| profile → opportunity repr | `intelligence/profile.extract` + `candidates.generate` | LLM decomposition with provenance grounding (stated/inferred, tempered), deterministic composer fallback; emerging-cluster intersection | LLM-proposed, engine-validated | no answer→trait matrix anywhere | capability `provenance` | capability confidence |
| retrieval → ranking | `intelligence/pipeline.run` + `ranker` | multi-component: capability fit (lexical+semantic), disposition fit (person×shape), emerging alignment, market demand, growth, economic, transition feasibility — coverage-renormalized weighted mean | statistical/ML | weights are one versioned dict | components + coverage shipped per rec | unscored components named |
| market → evidence | `world/apify_gateway` + `intelligence/market` | dated-postings windows, single-currency medians, cluster discovery | deterministic arithmetic | no | source/period/timestamp per claim | freshness → confidence state |
| intelligence → LLM | `llm/gateway.generate(structured_input)` | structured snapshots (profile, nature, ranking factors, evidence) — never a transcript | LLM | prompt versions | prompt_version + cost logged | narrative only |

## Gaps found and closed in this change

1. **Contradiction objects were thin** (`{dim, explored}`) — now carry
   severity, both evidence weights, the source mix, detection time, and
   ontology version (§13's contradiction contract).
2. **The §32 battery did not exist at API level** — added
   `tests/test_human_intelligence.py`: HTTP responses build the latent state
   with the full ConstructState field contract; uncertainty falls with
   consistent diverse evidence; contradictions become rich objects the
   policy can target; two different information states produce different
   eligible/ranked decision sets from the same endpoint (decision-log
   proven); ranking shifts when market evidence arrives; **an adversarial
   LLM returning absurd confidences and invented market numbers cannot
   touch authoritative state** (clamped traits, stripped market claims,
   score recomputable from shipped components); the LLM receives structured
   intelligence, never a transcript.
3. **No latency measurement** — `tests/test_online_latency.py` measures and
   bounds each stage. Measured on the suite host: evidence update ≈ 1.7 ms,
   context build < 1 ms, policy choice < 1 ms, full ranking compute ≈ 9 ms,
   cached ≈ 0.5 ms. The mathematical layer is ~3 orders of magnitude
   cheaper than one LLM call (4–10 s).

## Honest remaining limits

- Construct-level semantic similarity (embedding each construct and scoring
  free text against it) is only partially realized — free-text inference
  goes through LLM candidate evidence instead. Acceptable while the LLM
  extraction path has a deterministic fallback; revisit if extraction
  quality becomes the bottleneck.
- Opportunity retrieval is generative-from-profile by owner decision, not
  catalog-first; the structured catalog serves as reference and fallback.
- Outcome learning (§28) has the substrate (experiments, outcomes,
  feedback, decisions with propensities) but not the volume; ranking is not
  yet outcome-weighted (`reward_v2` when data exists).
- Supporting/contradicting evidence ids are queryable from the ledger
  (`EvidenceItem.dims`) rather than denormalized onto each construct state
  — a deliberate choice to keep session state compact.
