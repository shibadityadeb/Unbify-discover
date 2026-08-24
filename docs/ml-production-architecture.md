# ML Production Architecture

One deployable (Render) + static shell (Vercel) + PostgreSQL. The LLM is a
downstream synthesis layer; decisions come from evidence, mathematics, and
the promoted policy. Labels: **ONLINE** = executes in the live request path,
**OFFLINE** = never in a request, **SHARED** = data both sides read/write.

## Online (the live organism)

```
Vercel (apps/web, static)                                   ONLINE
    ↓ /v1 proxy
Render API (apps/api, uvicorn)                              ONLINE
    ↓
Journey orchestrator (app/orchestrator.py)                  ONLINE
    ↓
Evidence engine (app/signals.py sig_v2 + app/knowledge.py)  ONLINE
    ├─ repeat-discounted weights, diversity, recency
    ├─ contradictions preserved as first-class state
    └─ evidence ledger: every claim traces to a moment
    ↓
Online intelligence                                          ONLINE
    ├─ context build (app/policy.py:build_context, ctx_v1)
    ├─ safety gate (eligible_actions — the only action source)
    ├─ policy loader (app/policy_loader.py, 60 s cache)
    │     ├─ promoted LinUCB (app/policy_bandit.py)  ← model registry
    │     ├─ shadow candidate → shadow_predictions (never decides)
    │     └─ deterministic baseline (always available; fallback logged)
    └─ decision log: action, TRUE propensity, policy + feature version
    ↓
Opportunity engine (app/intelligence/*)                      ONLINE
    ├─ profile extraction (provenance-labeled capabilities)
    ├─ semantic matching (app/llm/embeddings.py, lexical fallback)
    ├─ market evidence (stored postings; sweeps deferred to jobs)
    ├─ coverage-renormalized deterministic ranking + five-path futures
    └─ disposition fit, emerging alignment, the Edge
    ↓
LLM Gateway (app/llm/gateway.py)                             ONLINE
    └─ names, narrates, explains — AFTER the numbers exist; never sets one
    ↓
User
```

Background, same deployable: in-process sweep runner + cron worker drain the
Postgres job queue (`FOR UPDATE SKIP LOCKED`) — Apify sweeps, reconciliation,
recompute. **ONLINE (asynchronous)**.

## Offline (the laboratory)

```
PostgreSQL                                                   SHARED
    ↓  policy_decisions (context, propensity, versions) + rewards
ml/datasets/build_bandit_dataset.py     versioned snapshot   OFFLINE
    ↓
ml/training/train_bandit.py             LinUCB fit           OFFLINE
    ↓
ml/evaluation/policy_evaluation.py      IPS + doubly-robust  OFFLINE
    ↓
scripts/promote_model.py                explicit promotion   OFFLINE
    ↓
model_registry (artifact stored in-row)                      SHARED
    ↓
app/policy_loader.py  → online runtime                       ONLINE
```

Promotion ladder: `candidate → evaluated → shadow → canary → production →
retired`, one stage at a time. Rollback = retire the newest production row;
the previous production row (or the baseline) takes over within one cache
refresh. Nothing unevaluated can decide for a user.

## Invariants the split enforces

- Remove the LLM → the journey, profile, ranking and policy all still run
  (the exact configuration the test suite exercises).
- Remove the ML artifacts → the deterministic baseline and mathematical
  ranking still produce the full experience.
- Remove live market data → stored + official evidence with honest
  freshness/coverage labels; nothing fabricated.
- Double the data → the offline loop trains better candidates and promotes
  them through the same registry without touching product code.

## Diagnostics

`GET /v1/internal/intelligence/status` (internal-guarded): policy type,
policy + feature version, registry provenance, degradation flag, shadow
presence, signal + ontology versions.
