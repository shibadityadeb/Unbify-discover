# My UNBIFY — product routing & contextual popups

Date: 2026-08-25. The activation layer: given what Discover already
understands, which UNBIFY capability would make the biggest difference now?
Everything lives in `apps/api/app/my_unbify.py` (routing_v1); the LLM plays
no part in routing (test-enforced by source inspection).

## ProductRoutingEngine

Routes are **capability conditions over existing profile state** — never
personas, never professions:

| Product | Condition family (reason codes) |
|---|---|
| Career | student_stage, employment_transition, stated_career_switch, employed_growth, stated_career_focus, direction_uncertain; suppressed for someone explicitly preserving + operating |
| Marketplace Build | builder_capability (building evidence, implementation leaning, independent-work history, **or deep domain expertise** — not developer-only, §24), stated_build_interest, income_bridge, income_pressure; a stated "not now" is a hard cap |
| Marketplace Need | operates something + stated/possible build need, time pressure |
| Suite | operates_something (founder, practice owner, freelance-with-clients — domain-neutral §12), growth direction, team coordination |
| Brain | team_context + stated/emerging knowledge problem + leads_people; a solo operator gets FUTURE ("when the context grows"), never a pitch |

Signals come from `practical_context` facts, the situation engine's
`team_size`, `current_world` (continuity/direction), and journey dims —
nothing is re-asked, nothing is invented. Tiers: PRIMARY (single top route,
score ≥ 0.5) / SECONDARY / OPTIONAL / FUTURE / NOT_READY (one answer decides)
/ NOT_RELEVANT. `noProductClearlyRelevant: true` is a first-class outcome
(§50). Every surfaced route carries reasonCodes, a grounded `because`,
confidence, the `need` it serves (the need precedes the product name, §42),
and `missing` facts.

## PopupDecisionEngine

Five popups (team_state, builder_intent, build_need, knowledge_complexity,
career_focus), each gated on "fact unknown AND routing-relevant", ranked by
routing information gain (how many routes are waiting on the fact). At most
**one** is ever returned; zero is the normal case. Answers write into
`practical_context` (+ the evidence ledger) through `apply_popup` — the
team answer shares the situation engine's `team_size` vocabulary so no
surface ever asks it twice. No separate My UNBIFY state store exists.

## API

- `GET /v1/my-unbify/{session_id}/routes` — tiers + summary + nextPopup
  (gated to MATERIALIZATION/DISCOVER_WORKSPACE like the intelligence
  endpoints).
- `POST /v1/my-unbify/{session_id}/popup` `{popupId, optionId}` — answer →
  evidence → updated routes in the same response.
- `POST /v1/my-unbify/{session_id}/activate` `{product, action}` — route
  interaction recorded as `DiscoveryFeedback(subject_kind="product_route")`
  so the learning layer optimizes for usefulness, not clicks (§36-37).

## UI

`workspace_summary` ships the routing block as `myUnbify`; the workspace
Actions view renders it above the tools: state summary → primary capability
with grounded why → secondary invites → the one open question, answered
inline with routing re-rendered in place. The backend owns the categories;
the frontend only renders (§13). Verified live: founder → team popup →
"team of 6-20" → builder popup → "yes" → Marketplace Build primary, Suite
secondary, build-need question next.

## Tests

`tests/test_my_unbify.py` — 18 tests covering the spec's mandatory ten
(founder/team popup, solo-vs-team divergence, knowledge complexity → Brain,
students ± builder capability, between-roles income bridge, stated build
intent both ways, owner build-need, no-product outcome, LLM exclusion) plus
the three cross-profile tests (§46-48), popup hygiene (never ask what is
known, reject unknown options), HTTP-level flow, and explainability of every
surfaced route. Full suite: 318 passed.
