# ML Production Audit

Audited from code — imports, call sites, runtime configuration, and tests —
not from documentation. Dated 2026-08-24, at Alembic 0016.

## Verdict

```
PARTIALLY ONLINE — FIXED
```

Before the intelligence-engine change (org PR #2): the **mathematical
intelligence** (evidence accumulation, information-gain policy, deterministic
ranking) was fully online, and the ε-greedy baseline logged true
propensities — but the **model registry was decorative**: `promote_model.py`
flipped states that nothing in the production runtime read, so no
trained/promoted model could ever influence a live request. LinUCB existed
only under `ml/` (offline).

After PR #2 plus this change: the registry drives the live decision path,
with load / use / shadow / rollback / fallback all test-proven **through the
HTTP API**, and a diagnostic endpoint exposes what is actually deciding.

## A. Online path (exact, per live request)

```
POST /v1/discover/sessions/{id}/responses          apps/api/app/api/v1.py
  → orchestrator.respond_and_next()                app/orchestrator.py
      → signals.apply_evidence()                   app/signals.py  (sig_v2:
          pos/neg weights, repeat discounting, diversity, contradictions)
      → orchestrator._decide()
          → policy_loader.active(db)               app/policy_loader.py
              → newest model_registry row, family="policy",
                state="production", artifact JSON
              → policy_bandit.ServingBanditPolicy  (LinUCB inference)
              → or RuleBasedExperiencePolicy       (baseline, always available)
          → policy.decide()                        app/policy.py
              → build_context()   (ctx_v1: evidence, uncertainty, fatigue,
                                   contradiction readiness, reveal readiness)
              → eligible_actions()  (safety gate — the ONLY action source)
              → chosen action + TRUE propensity + per-action values
              → PolicyDecision row (policy_version, feature_version,
                context, eligible set, propensity, timestamp)
          → policy_loader.record_shadow()  (shadow candidate scored on the
            identical context → shadow_predictions; never decides)
      → interaction rendered → response → loop

workspace "opportunities" tile / GET …/intelligence/recommendations
  → intelligence/pipeline.run()   profile → candidates → evidence →
    coverage-renormalized deterministic ranking → five-path futures →
    LLM explains AFTER scoring (never sets a number)
```

## B. Offline path

```
PolicyDecision + reward_components (production Postgres)
  → ml/datasets/build_bandit_dataset.py    (versioned snapshot)
  → ml/training/train_bandit.py            (LinUCB fit; DR self-evaluation;
                                            writes CANDIDATE registry row
                                            with inline artifact)
  → ml/evaluation/policy_evaluation.py     (IPS + doubly-robust gate,
                                            feature space discovered from log)
  → scripts/promote_model.py               (explicit one-stage promotion:
                                            candidate → evaluated → shadow
                                            → canary → production; → retired)
```

## C. Registry path

```
promotion (scripts/promote_model.py)
  → model_registry.state = "production"        (artifact stored IN the row —
                                                Postgres is the bridge)
  → app/policy_loader.refresh()                (60 s cache; startup + TTL)
  → ServingBanditPolicy                        (guardrails: eligible-only,
                                                exploration ≤ 0.15, feature-
                                                contract validation)
  → live decision, version + feature_version logged on the PolicyDecision
Rollback: retire the newest production row → previous production row takes
over on next refresh → none left → deterministic baseline. Fallback events
are logged (unbify.policy_loader warning + degraded_to_baseline in status).
```

## D. Component classification

| Component | Class |
|---|---|
| `app/policy.py` (baseline ε-greedy, context, eligibility) | ONLINE |
| `app/policy_loader.py`, `app/policy_bandit.py` | ONLINE |
| `app/signals.py`, `app/knowledge.py` (evidence ledger) | ONLINE |
| `app/intelligence/*` (pipeline, ranker, matcher, disposition, edge) | ONLINE |
| `app/llm/gateway.py`, `app/llm/embeddings.py` | ONLINE (synthesis/semantics only) |
| `app/world/*` (Apify gateway, jobs, worker) | ONLINE (background) |
| `model_registry`, `policy_decisions`, `shadow_predictions` tables | SHARED |
| `ml/datasets`, `ml/training`, `ml/evaluation` | OFFLINE |
| `ml/policies/linucb.py` | OFFLINE (training-side twin of the serving class) |
| `ml/features/profile_features.py` | OFFLINE (dims featurizer; serving uses the ctx_numeric contract) |
| `scripts/promote_model.py` | OFFLINE (governance) |

No DEAD components; `ml/policies/linucb.py` and `app/policy_bandit.py` are
deliberate twins (training vs serving) sharing the artifact schema.

## E. Definition-of-online checklist

1. Render runtime contains inference code — ✅ `app/policy_bandit.py`, numpy in `apps/api/requirements.txt`, whole repo deployed by `render.yaml`.
2. Production imports it — ✅ `orchestrator._decide → policy_loader`.
3. A live request invokes it — ✅ proven through HTTP in `tests/test_ml_online_proof.py`.
4. It receives real session context — ✅ `build_context` from live dimensions/engagement/counters.
5. Produces an action selection — ✅.
6. Can change production behavior — ✅ the chosen action IS the next interaction.
7. Version logged — ✅ `policy_version` + `feature_version` on every `PolicyDecision`.
8. Deterministic fallback — ✅ baseline always constructible; degradation logged.
9. Loads the currently promoted model — ✅ newest production-state registry row, 60 s refresh.
10. Tests prove the request path reaches the ML layer — ✅ API-level tests (registry switch A→B→rollback through HTTP; status endpoint).

## F. Deployment proof

`render.yaml` deploys the repository root; the web service installs
`apps/api/requirements.txt` (includes `numpy>=1.26`) and runs
`alembic upgrade head` before uvicorn, so `model_registry.artifact` (0015)
and `policy_decisions.feature_version` (0016) exist before the first
request. The serving code lives inside `apps/api/app/` — no `ml/` import in
the request path, so the online runtime has no dependency on the offline
package.

`GET /v1/internal/intelligence/status` (internal-guarded) reports live:
`policy_type`, `policy_version`, `feature_version`, `loaded_from_registry`,
`degraded_to_baseline`, `shadow_active`, `signal_version`, `ontology_version`.

## G. Remaining honest risks

- No candidate has been promoted with **real** production data yet — the
  logged-decision volume is still small. The machinery is proven with
  synthetic-but-valid artifacts; the first real promotion should go
  candidate → shadow and sit there while `shadow_predictions` accumulates
  disagreement data.
- The serving policy is inference-only by design: online *adaptation*
  happens through the offline train → DR gate → promote loop, not
  in-request weight updates. This is the safe reading of "online learning";
  revisit only when decision volume justifies it.
- Reward linkage beyond calibration/completion (opportunity exploration,
  experiment outcomes) is recorded but not yet folded into the composite
  reward — a `reward_v2` decision for when outcome data exists.
