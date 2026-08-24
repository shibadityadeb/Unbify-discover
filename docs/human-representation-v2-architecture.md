# Human Representation V2 — Architecture

The hybrid: interpretable latent state AND per-construct semantic
representation, fused by one authoritative evidence engine, feeding hybrid
person→opportunity matching. Labels: ONLINE / OFFLINE / PRECOMPUTED /
CACHEABLE / LLM-BASED.

```
USER
 ↓
EVIDENCE                                                       ONLINE
 ├─ structured responses (options, rankings, spectra)
 ├─ free text → LLM candidate evidence            LLM-BASED, validated
 └─ free text → semantic reading vs construct     ONLINE (lexical fallback)
    anchors (app/semantics.py, sem_v1) — deduped
    per response against the LLM's claims
 ↓
┌──────────────────────────────────────────────────────────────┐
│ HUMAN REPRESENTATION                                          │
│                                                               │
│ Interpretable state (authoritative)      Semantic state       │
│  belief · confidence · variance           construct anchors    │
│  evidence counts · source mix             (PRECOMPUTED from    │
│  diversity · recency · corrections        the versioned        │
│  contradictions (severity, both           taxonomy; embeddings │
│  weights, source mix, detectedAt)         CACHEABLE forever)   │
│                                           person surface =     │
│  ONE fusion engine: signals.apply_        stated capabilities  │
│  evidence (sig_v2) — reliability tiers    + measured leanings  │
│  (correction 0.95 … semantic 0.35),                            │
│  repeat discounting, diversity;                                │
│  semantics support, never decide                               │
└──────────────────────────┬───────────────────────────────────┘
                           ↓
              CANDIDATE OPPORTUNITIES                          ONLINE
              ↙                        ↘
   canonical retrieval          generative discovery
   (Opportunity catalog:        (profile ∩ emerging market
   dim-preference fit on        ∩ person nature; LLM proposes,
   MEASURED state, hard         deterministic composer stands in)
   filters + intent gate)
              ↘                        ↙
        one normalization (_clean, origin-tagged)
                           ↓
        one ranking (coverage-renormalized components:          ONLINE
        capability fit · semanticFit · disposition · emerging ·
        market demand · growth · economic · feasibility)
                           ↓
        market validation (sourced, timestamped, honest)        ONLINE
                           ↓
        LLM synthesis (structured snapshots in, prose out;      LLM-BASED
        adversarially fenced — cannot move a trait, score,
        or market number)
                           ↓
                          USER
```

OFFLINE (unchanged): decision/reward snapshots → LinUCB training → doubly-
robust gate → registry promotion → online loader (60 s refresh, shadow,
rollback, baseline fallback).

## Degradation

- Embeddings away → lexical anchors and lexical matching; `semanticFit`
  honestly unscored (coverage-renormalized), noted in the breakdown.
- LLM away → structured + semantic paths still build the profile (test-
  proven over HTTP); deterministic composers narrate.
- Catalog empty → generative discovery alone; catalog present → hybrid.
- Semantic evidence can never: exceed weight 0.35, escape repeat
  discounting, survive an explicit correction, or manufacture a
  contradiction on its own.

## Versions carried by every output

`dims_v1` (ontology) · `sig_v2` (fusion) · `sem_v1` (semantic
representation) · embedding model (per cache row) · `ctx_v1` /
`ctx_numeric_v1` (policy features) · ranker weights (published per
breakdown) · prompt versions (per LLM call).
