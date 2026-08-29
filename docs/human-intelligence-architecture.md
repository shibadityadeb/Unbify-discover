# Human Intelligence Architecture

How UNBIFY understands a person and matches opportunity space — the online
organism and the offline laboratory, and the boundary that keeps the LLM
articulate but never authoritative.

## ONLINE (executes per live request)

```
HTTP response
    ↓
EVIDENCE (app/signals.py sig_v2, app/knowledge.py)
    every answer → weighted directional evidence; repeats discounted,
    diversity tracked, recency stamped, ledger row per update;
    corrections carry near-maximum weight and 0.95 reliability
    ↓
HUMAN STATE (session.dimensions, ontology dims_v1)
    per construct: belief · confidence · variance · evidence count ·
    source mix · diversity · recency · ontology version
    ↓
UNCERTAINTY (information_gain_estimate)          what don't we know?
CONTRADICTIONS (first-class objects)             where are we unstable?
    severity + both evidence weights + source mix + detection time;
    never averaged; the policy can probe them deliberately
    ↓
POLICY CONTEXT (build_context, ctx_v1)
    info gain · thinnest dims · falsifiable hypotheses · overclaim risk ·
    fatigue · reveal readiness · contradiction readiness
    ↓
CONTEXTUAL POLICY (policy_loader → registry LinUCB | ε-greedy baseline)
    eligible-only, capped exploration, TRUE propensity logged with
    policy + feature version — different states, different decisions
    ↓
OPPORTUNITY INTELLIGENCE (app/intelligence/*)
    profile extraction (provenance: stated vs inferred, tempered)
    candidates from profile ∩ emerging market ∩ person-nature
    per candidate: capability fit (lexical + embedding) · disposition
    fit (person × work shape) · emerging alignment · market demand ·
    growth · economic · transition feasibility
    coverage-renormalized score, five-path futures, inspectable factors
    ↓
MARKET EVIDENCE (world gateway + intelligence/market)
    sourced · timestamped · dated-window arithmetic · single-currency
    medians · freshness → confidence; sweeps deferred to jobs;
    missing evidence lowers coverage, never becomes a number
    ↓
LLM SYNTHESIS (llm/gateway — structured snapshots in, prose out)
    names the Edge, explains the ranking, voices the contradiction;
    proposals clamped/stripped at every boundary; deterministic
    composers stand in when it is away
    ↓
User experience (reveals gated on evidence depth; calibration and
"would you explore this?" feed back as high-strength evidence)
```

## OFFLINE (never in a request)

```
policy_decisions (context, true propensity, versions) + rewards + feedback
    ↓  ml/datasets — versioned snapshots
    ↓  ml/training — LinUCB candidates (artifact = registry schema)
    ↓  ml/evaluation — IPS + doubly-robust gate
    ↓  scripts/promote_model.py — explicit, one stage at a time
    ↓  model_registry (SHARED, artifact in-row)
    ↓  app/policy_loader (ONLINE) — 60 s refresh, shadow, rollback,
       baseline fallback with logged degradation
```

## The four questions (§39), answered from code

- **Remove the LLM** → evidence, human state, uncertainty, contradictions,
  next-action selection, and ranking all continue (the test suite's exact
  configuration — the gateway is off under APP_ENV=test).
- **Remove all training data** → the ε-greedy information-gain baseline and
  the mathematical ranking are the default path; nothing requires a fitted
  model to exist.
- **Add data over time** → the offline loop trains, DR-gates, and promotes
  through the registry; the loader hot-swaps within 60 s, and rollback is
  one registry state change.
- **Give the LLM the structured intelligence** → it receives snapshots
  (profile, nature, contradictions, ranking factors, evidence) and returns
  narrative that is clamped to what the evidence established — the "wow"
  without the invention. Adversarial test: a lying LLM cannot move a trait,
  a score, or a market number.
