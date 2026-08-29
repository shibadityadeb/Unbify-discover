# Domain Bias Analysis (V4 audit)

Date: 2026-08-25. Scope: why a doctor who says "I run a clinic and want to
grow it, I don't want to leave medicine" is pushed toward SEO/domain-master
style career switches, and every place the stack is better at understanding
technical engineers and founders than everyone else.

The one-line diagnosis: **the human-state core is mostly universal, but every
layer that touches the person's *world* — status capture, fact vocabulary,
question eligibility, intent, retrieval, ranking — either has no concept of
"the profession I already have" or actively rewards founder/tech answers.**
"I want to grow what I already do" is not representable anywhere in the
system today; the nearest representable intents are "paid more, employed" and
"running my own thing", so a clinic owner is coerced into the founder lane
and ranked against generic business/tech opportunities.

---

## 1. Question / interaction layer

Question banks (there is no single journey file):

| Bank | File | Count |
|---|---|---|
| Journey `INTERACTIONS` | `app/catalog.py:7` | 33 |
| Workspace `QUESTIONS` | `app/workspace.py:21` | 10 |
| Clarifications | `app/interpretation.py:198` | 1 |
| Situation fallbacks | `app/situation.py:70` | 4 |
| Direction question | `app/insights.py:245` | 1 |

Classification of the 33 journey items: **~19 UNIVERSAL, ~6
EMPLOYMENT-ASSUMING, ~6 FOUNDER-BIASED, ~2 TECH-BIASED.** The core scenario
craft is good; the bias is concentrated, not smeared.

### Worst offenders (quoted)

- `sc_biz_stage` (`catalog.py:176`) — "The thing you're building — how far
  along is it?" with options *Still an idea / Being built / First customers /
  Real revenue*. A literal SaaS stage ladder, gated `requires_status:
  ["founder"]` — so every practice owner mis-bucketed as "founder" gets a
  question they cannot answer.
- `tt_build_sell` (`catalog.py:17`) — "It's built. It works. Nobody's using
  it yet." Product-launch frame with no referent for a nurse or teacher.
- `sc_tried_earning` (`catalog.py:165`) — "Have you ever seriously tried to
  earn money from something of your own?" asked of everyone; "Not really" is
  scored `risk_tolerance -0.2` — non-founders are trait-penalized.
- `al_status` (`catalog.py:129`) — status options are Employed-good /
  Employed-stale / Founder-business-owner / Freelance / Studying / Between.
  **No practice/clinic owner, shift worker, public-sector, portfolio,
  retired.** Worse, status is scored as personality: picking `founder` grants
  `risk_tolerance +0.35, initiative +0.3`; `employed_good` grants only
  `stability +0.2`.
- Workspace `q_skills` (`workspace.py:31`) — the only "making" option is
  "Building / coding". No clinical/caring, manual/repair, craft, regulatory,
  or equipment option exists anywhere in the product.
- Workspace `q_entrepreneur` (`workspace.py:91`) — "Owning something of your
  own, someday" asked of every user; "Not really for me" scored toward
  `risk_tolerance -1`.
- The **only clarification the product knows how to ask** is
  `manage_software_scope` (`interpretation.py:199`): "When you say you manage
  software, which is closest?" The only ambiguity the system can resolve is a
  software ambiguity.
- Situation fallback ambition (`situation.py:82`): next-two-years options are
  *Paid a lot more, still employed / Running my own thing / Genuinely not
  sure*. "Grow the thing I already run" and "get better at my current craft"
  are not answerable.
- Direction question (`insights.py:245`): *Staying employed, but better paid
  / Building something of my own / Genuinely don't know yet.* Same binary.

### Question selection is world-blind

Selection is two-stage and neither stage sees profession/domain:

- Stage A (`policy.py:280 decide` → `build_context:164` →
  `choose_action:106`): context keys are journey-mechanical (chapter,
  evidence counts, thin dims, fatigue). No profession/domain/status key
  exists in `ctx_v1` (`policy.py:223-247`) — so neither the rule policy nor
  any learned bandit can ever condition on the person's world.
- Stage B (`orchestrator.py:204 _pick_definition` → `_eligibility:184`):
  gates on chapter, dedupe, `requires_status`, `practical_key`,
  `low_information_value`, then **picks `pool[0]` in file order**
  (`orchestrator.py:224`).
- The one designed mechanism for adapting wording to a person's world —
  `dynamic_scenario_v1` (`llm/prompts.py:149`) — is **dead code**, never
  called.
- The one profession-aware selector (`situation.py:180`, sees `field`,
  `worksWithSoftware`, `runsSomething`) runs post-journey only.

### Hardcoded software defaults in fact extraction

- `llm/prompts.py:197-200` restricts extractable facts to a tech vocabulary:
  `works_with_software, hands_on_technical, coordinates_delivery,
  technical_decision_authority, builds_things, commercial_evidence…` — no
  clinical, licensed, physical, service, or regulated-work fact keys.
- `orchestrator.py:443` sets `set_position(session, {"domain": "software"})`
  whenever `hands_on_technical` or `builds_things` fires. **A chef or a
  mechanic who "builds things" is silently labeled a software worker.** This
  is a single-line landmine and likely a direct cause of tech-flavored
  downstream retrieval.
- `closing_planner.py:48 _detect_absence` fires only for software people;
  `closings.py:309` label map is 4/9 software-specific.

## 2. Dimension ontology (`dimensions.py`, dims_v1)

The 43 constructs are mostly universal — that core survives V4 intact. But
anchors are also the **semantic scoring surface** (`semantics.py:39` builds
embedding/lexical anchors straight from `pos`/`neg` phrases), so anchor bias
is scoring bias on free text:

- `implementation_affinity` — "building the thing and shipping it".
  "Shipping" is software vernacular; a surgeon operating never matches.
- `adaptability` — codes craft mastery as the *negative* pole ("one steady
  craft").
- `revenue_ambition` — "building something that makes real money" vs salaried
  work as the negative pole.
- The `economic` family reads as a startup-readiness battery
  (`risk_tolerance` "bets", `capital_availability` "money you could put in
  tomorrow", `sales_comfort` "asking for the money").
- `audience` — creator-economy framing ("people who already follow you").
- `velocity` — "fast and rough" is actively wrong-signed for clinical,
  legal, structural, aviation work where fast-and-rough is malpractice.
- `credentials` — the negative pole ("proof from work you've actually done")
  is phrased as the virtuous one: tech credential-skepticism baked into an
  anchor.
- Structurally missing constructs: care/service orientation, physical or
  embodied skill, safety-critical precision, regulatory judgement, emotional
  labour, crisis response.
- `CHAPTER_FOCUS` routes ALIGNMENT at `["economic", "leverage", "ai_era",
  "execution"]` — the final chapter's targeting is aimed at the three most
  founder/tech-flavored families.

## 3. Status & professional-position model (`professional.py`)

- `STATUS_MAP` (`professional.py:12`): employed / founder / freelance /
  student / between_roles. A clinic-owning doctor, a firm partner, a studio
  owner has no representation except "founder", which erases the profession.
- `DOMAIN_KEYWORDS` (`professional.py:47`) is a 10-domain keyword dictionary
  — health exists, but keyword-only, flat (no subdomain/role/ownership), and
  first-match-wins.
- The heuristics (`heuristic_extract:61`) detect founder-shaped facts
  (`builds_things`, `commercial_evidence`) and nothing profession-shaped
  (no `runs_practice`, `licensed_profession`, `patient/client work`).
- Career continuity: the literal concept exists **nowhere** in the codebase.
  The only intent axis modeled anywhere is employment-vs-entrepreneurship.

## 4. Opportunity generation / retrieval / ranking

The stack is architecturally profession-neutral but empirically tech-loaded.
The ranker itself is honest (evidence-gated, coverage-renormalized); the bias
lives in what feeds it.

### 4.1 The doctor failure, traced end to end

"I am a doctor. I run my own clinic. I don't want to leave medicine."

1. `interpretation.py:47` — the substring `"i run a"` sets
   `current_status = "founder"`. That is the **only** fact extracted; no fact
   key for profession, role, or field exists (`ALLOWED_FACT_KEYS`,
   `interpretation.py:22-27` — 4 of its 13 keys are technical).
2. `"clinic"` is not an occupation alias (`world/ontology.py`
   substring-matches the 34 seeded occupations), so no
   `current_occupation_title` is set. "I'm a developer" resolves instantly.
3. `profile.py:127` — status founder → `entrepreneurial_intent =
   "operating"`.
4. `opportunity_profile.py:57-58` — operating → intent `independence`,
   strength 0.9.
5. `opportunity_profile.py:106-107` — `independence` penalizes **every
   `career` candidate to 0.35** ("actively leaving employment").
6. `candidates.py:171-196` — all five deterministic fallback templates are
   "{domain} × AI" (AI Implementation Specialist, AI-assisted practice,
   AI workflow design, automation service, AI adoption consulting), with
   `aiLeverage` hardcoded 0.80–0.90. There is no "grow the clinic" template.
7. `pipeline.py:82-85` — the `leverage` path pre-empts `evolution`
   (continuity) whenever `aiLeverage >= 0.65`, which the fallback always
   hardcodes — so the continuity bucket comes back empty and disappears
   silently (`pipeline.py:264-267`).

The system concludes: a founder who wants to leave employment and start an
AI automation business. The profession was never stored.

### 4.2 Structural findings

- **No ranker component measures profession continuity.** Zero of 13
  components (`ranker.py:7-21`) consider the user's current field.
  `leverageFit` measures whether the person *has* domain expertise, never
  whether the candidate *is in* that domain. (`world/matching.py:182` has an
  `experience_leverage` factor; the intelligence stack doesn't use it.)
- **`Opportunity.industries` exists (`models.py:238`) and is never read** by
  retrieval or ranking — a nurse and a DevOps engineer retrieve from an
  identical pool filtered only by psychological dimensions.
- **Candidate types are 4** (`career/business/skill/transition`,
  `candidates.py:18`). `world/matching.py:272` writes richer `pathway_type`
  values (`practice_ownership`, `contracting`, `training`…) that fall
  through `_PATHWAY_TO_TYPE` (`candidates.py:102`) to `"career"` — a
  materialized "own practice" opportunity bypasses the intent gate.
- **Seed catalog: 12 rows, zero healthcare/legal/trades/education growth
  paths** (`opportunities.py:10-117`). The single `health`-tagged row is
  `career_product_translator` — i.e. *leave the clinic, join a product
  team*. Every row has `ai_leverage_score >= 0.6`. No row for practice
  ownership, specialization, teaching, or growing an existing business.
- **Official market evidence is 21/21 software/AI** —
  `PROJECTION_OBSERVATIONS` (`ontology_seed.py:486-535`) covers only tech
  occupations. Tech candidates earn `marketDemand` (0.13) + `yoyGrowth`
  (0.08) at high confidence (~0.64); everyone else's evidence falls under
  the 0.4 confidence threshold and abstains. Coverage renormalization is
  fair in principle, but only tech candidates can bank 0.21 of weight in
  high-value market components.
- **Transition ontology: 9 of 25 edges originate from Software Engineer**;
  physician, lawyer, shop owner, farmer have zero outbound edges
  (`ontology_seed.py:345-397`) — the ontology-edge fallback yields nothing
  for them.
- **Queries** (`queries.py:26-43`): occupation is slot 1 (good), but nearly
  every other slot appends `" AI"` / `" automation"` / `" consultant"`, and
  candidate searchTerms (all "{domain} AI" on the fallback path) take
  priority over industries within `MAX_LIVE_QUERIES = 6`. Emerging clusters
  feed back into generation (`pipeline.py:118-121`) — a closed feedback loop
  toward AI-titled postings.
- **`_direction_intent` cannot express "grow what I already do"**
  (`insights.py:245-254`), and `unsure` produces no intent at all
  (`opportunity_profile.py:50-55`).
- **No licensing/regulatory gate in the intelligence stack** (ranker
  `_DIFFICULTY` has no licensing awareness; `world/matching.py:63-80` has a
  `_license_gate` the stack doesn't use).
- `economic` divides salary medians by a hardcoded `150000` regardless of
  currency (`ranker.py:61`).
- `professional.py:76-79` — `DOMAIN_KEYWORDS` is first-match-wins with
  `"software"` first and `"engineer"` in its list: "biomedical engineer at a
  hospital" → domain software.
- `interpretation.py:28-29` — `SOFTWARE_WORDS` includes "system(s)",
  "program(s)": "I run a patient records system" sets
  `works_with_software=True`; combined with `builds_things`,
  `world/ontology.py:142-145` swaps in `software_construction` at 0.8 for a
  clinician.
- `edge.py:96-114` — fallback narrative unconditionally frames AI as the
  amplifier and "one-to-one work" as the thing to grow beyond — a downgrade
  framing for professions that are one-to-one by design (GP, therapist,
  attorney).
- `explain.py:44-46` — unconditional "two honest hours this week" self-study
  advice; measured `time_availability` is computed but never consulted.

### 4.3 Highest-leverage fixes (ranked)

1. Store profession/role/field as structured facts; stop `"i run a"` →
   founder from erasing the profession (practice ownership is a *secondary
   role*, not a career exit).
2. Make continuity a first-class variable (`career_continuity_preference`)
   read from explicit statements and the direction question; explicit intent
   overrides inference.
3. Classify every candidate's `domain_relationship`
   (within/adjacent/cross/new) and add a continuity-aware
   `currentWorldFit` ranker component with a hard guardrail: continuity =
   preserve ⇒ new-domain candidates cannot occupy top slots.
4. Replace the all-AI fallback templates with domain-neutral opportunity
   *shapes* (practice_growth, specialization, operational_improvement,
   service_expansion, team_building, teaching/advisory, technology_
   enablement) parameterized by the person's world — AI variants become
   conditional.
5. Fix `_path` precedence so `evolution` (continuity) isn't pre-empted by
   hardcoded `aiLeverage`.
6. Give the candidate generator the person's world: current world, change
   direction, continuity — not just traits + skills.
7. Balance market seed evidence (or accept abstention symmetrically) and
   make queries domain-first without unconditional AI suffixes.

---

*The architecture that fixes this is specified in
`docs/domain-agnostic-architecture.md` (V4): ProfessionalIdentity +
CurrentWorld + ChangeDirection as structured state; continuity-aware
retrieval and ranking; domain-aware question surfaces over the same
universal constructs.*
