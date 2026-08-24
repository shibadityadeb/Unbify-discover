# Opportunity Profile V3 — Architecture

Five questions, five structured reads — then one ranking that can say
"excellent long-term, not realistic right now."

```
                        HUMAN
                          │
         ┌────────────────┼────────────────┐
         ▼                ▼                ▼
    PREFERENCES      CAPABILITIES       INTENT (intent_v1)
    43-dim latent    extracted, with    stated direction ≻ facts ≻
    state, sig_v2    stated/inferred    measured pressure ≻ behavior;
    [ONLINE,         provenance         strength·confidence·horizon
    PERSISTED,       [ONLINE,           [ONLINE, EXPLICIT+INFERRED]
    INFERRED]        INFERRED]
         │                │                 │
         ▼                ▼                 ▼
    READINESS        LEVERAGE          CONSTRAINTS
    (readiness_v1)   (leverage_v1)     hard gates (intent gate,
    time·capital·    measured assets × catalog filters, geography)
    pressure, from   shape relevance × vs soft preferences
    measured dims    confidence; named [ONLINE, EXPLICIT]
    [ONLINE]         drivers [ONLINE]
         │                │                 │
         └────────────────┼─────────────────┘
                          ▼
                      BEHAVIOR
        feedback · calibration · exploration → evidence
                          ▼
                  OPPORTUNITY MATCH                     [ONLINE]
        13 coverage-flagged components; fitVector per rec;
        unknown = unscored + renormalized, never low
              ┌───────────┼───────────┐
              ▼           ▼           ▼
           MARKET      TIMING       RISK
        (sourced,   (emerging     (disposition +
        dated,      alignment)    readiness)
        honest)
              └───────────┼───────────┘
                          ▼
                      OUTCOME (outcome_v1)              [PERSISTED]
        L1 engagement → L2 intent → L3 completion →
        L4 real-world → L5 reported value; queryable chain
                          ▼
                      LEARNING                          [OFFLINE]
        datasets → DR gate → registry → online loader
```

LLM-GENERATED PRESENTATION: the explainer receives the named fitVector,
disposition drivers, nature phrases and evidence — it narrates why-you /
why-this / why-now / what's-missing / what-next; it can invent none of them
(adversarially test-pinned: fabricated intent, capability, readiness never
become authoritative).

Longitudinal: `ProfileVersion` checkpoints at chapter boundaries;
`profile_delta` names what moved, with the evidence-source mix that moved
it; sessions persist and a later request sees the same state (test-pinned).

Internal surfaces: `/internal/profile/{id}/delta`,
`/internal/profile/{id}/outcomes`, `/internal/intelligence/status`.
