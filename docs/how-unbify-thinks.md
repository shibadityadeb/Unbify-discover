# How UNBIFY Thinks

The life of one answer — from a sentence a person types, through the evidence
and opportunity engines, to the map they see and the models that learn from
it. Every diagram here maps to shipped code. The LLM extracts structure and
narrates; it **never sets scores, never sets demand, never routes**.

---

## 00 · The whole map

Five layers. The person only ever sees the first one.

```mermaid
flowchart TD
    U(("the person")) -- "answers (authoritative)" --> WEB["WEB · the journey<br/>4 chapters · scenarios · free text<br/>audit · My UNBIFY workspace"]
    WEB -- HTTPS --> API["FastAPI /v1<br/>sessions · workspace · my-unbify"]
    API --> LLM["LLM gateway<br/>extracts structure, names, narrates<br/><i>never scores · never routes</i>"]
    API -- "every answer" --> EV["EVIDENCE ENGINE — the human state<br/>43 dimensions with confidence · facts with provenance<br/>contradictions · semantic inference<br/>Current World: identity · continuity · direction"]
    EV -- "profile + world" --> INT["INTELLIGENCE ENGINES"]
    INT --> P1["Opportunity pipeline<br/>spaces → gate → rank"]
    INT --> P2["World matching<br/>34 occupations · fit"]
    INT --> P3["Market evidence<br/>postings · projections"]
    INT --> P4["Product routing<br/>Career · Marketplace · Suite · Brain"]
    P1 & P2 & P3 & P4 --> SURF["SURFACES<br/>Edge · Opportunity Radar · Opportunity Map · Transfer list · My UNBIFY<br/><i>every number carries its source; unknown stays unknown</i>"]
    SURF -- "rendered back" --> U
    SURF -. "events · rewards · feedback" .-> ML["LEARNING LOOP<br/>datasets → training → registry → policy"]
    ML -. "a better next question" .-> WEB
```

## 01 · The journey — how a question is chosen

The four-chapter journey is not a script. A **policy** (rule baseline, or a
trained bandit promoted from the model registry) looks at what is still
uncertain and picks the next interaction *type*; the orchestrator picks the
concrete question the person is eligible for. The ε-greedy policy logs its own
propensities so the offline learner can evaluate it honestly later.

```mermaid
flowchart LR
    S["SESSION STATE<br/>thin dimensions · fatigue<br/>chapter · evidence counts"] -- ctx_v1 --> POL["POLICY<br/>rule baseline or bandit<br/>ε-greedy · logs propensity"]
    POL -- "action type" --> ORC["ORCHESTRATOR<br/>eligibility: chapter · status<br/>already asked · info value"]
    ORC -- "one question" --> PERSON["THE PERSON<br/>scenario · slider · sort<br/>free text · clarification"]
    PERSON -- "answer → hidden signals →<br/>evidence ledger → dimensions move" --> S
    POL -. "decision + propensity logged" .-> LOG[("outcome ledger")]
```

Scoring weights are stripped before content reaches the browser — the client
never sees what a choice measures.

## 02 · One sentence becomes structure

The most important moment in the system. Two extraction passes run —
deterministic heuristics always, the LLM when available, both confined to an
allow-listed fact vocabulary. Preserve-patterns are checked before
switch-patterns, so *"I don't want to leave"* can never read as leaving.

```mermaid
flowchart TD
    T["“I run my own clinic. I don’t want to leave medicine.”"]
    T --> F1["runs_own_practice = true<br/>practice_kind = clinic<br/>status = practice_owner"]
    T --> F2["career_continuity = preserve"]
    T --> F3["domain = health<br/><i>most-evidence-wins keywords;<br/>LLM normalizes unknown professions</i>"]
    F1 --> W1["PROFESSIONAL IDENTITY<br/>primary role: doctor<br/>second role: practice owner<br/>domain terms: clinic · health · …"]
    F2 == "explicit — authoritative,<br/>correctable (latest wins)" ==> W2["CAREER CONTINUITY<br/>preserve_current_profession"]
    F3 --> W3["CHANGE DIRECTION<br/>target: current profession<br/>direction: grow<br/><i>never inferred from traits</i>"]
    W1 & W2 & W3 --> CW["CURRENT WORLD · world_v1"]
    CW --> RULE["Profession is context — never personality.<br/>“doctor” moves zero trait dimensions."]
```

## 03 · Continuity sets the opportunity space

Before any candidate is generated, a **space selector** turns continuity +
direction into weights over three spaces. Space tier decides ordering
*first*; score only ranks within a tier. A weight below .20 keeps exactly one
visible row — curiosity is honored, primacy is not negotiable.

| Continuity | current world | adjacent | new world |
|---|---|---|---|
| "I'm staying" (preserve, explicit) | **.70** | .22 | .08 |
| mostly preserve | **.55** | .30 | .15 |
| nothing stated (unknown) | .33 | .33 | .33 |
| open to transform | .25 | .35 | **.40** |
| "I want out" (switch, explicit) | .10 | .30 | **.60** |

## 04 · The opportunity engine

The decisive stage is the **eligibility gate**: it runs *before* any scoring,
reads only structure (shape, relationship, continuity), and rejected
candidates never meet the ranker — so semantic similarity, AI leverage and
market demand structurally *cannot* override the person's stated world.
Rejections ship in the payload with reasons.

```mermaid
flowchart LR
    IN["Capability profile<br/>+ Current World"] --> GEN["CANDIDATE GENERATION<br/>LLM (world-aware prompt)<br/>6 growth shapes (deterministic)<br/>canonical catalog · ontology edges<br/>emerging clusters<br/><i>no market numbers survive</i>"]
    GEN --> REL["RELATIONSHIP<br/>within current world<br/>adjacent · new world<br/><i>from the person’s own terms</i>"]
    REL == "STAGE 1 GATE<br/>explicit preserve × transition shape" ==> REJ["rejected[] in payload<br/>explained, never hidden"]
    REL -- eligible --> RANK["EVIDENCE + 14-COMPONENT RANKER<br/>currentWorldFit · intentFit · skill overlap · readiness<br/>leverage · disposition · semantic · market · AI · economics<br/><i>coverage-renormalized — unknown is unscored, never zero</i>"]
    RANK --> ORD["SPACE-TIERED ORDERING<br/>primary space leads whatever raw scores say"]
    ORD --> EXP["EXPLANATION<br/>full fit vector on every rec —<br/>never one opaque number"]
    SWEEP["Live market sweep<br/>deferred background job"] -.-> RANK
```

## 05 · The proof — same candidate, opposite fates

A synthetic **Security Engineer** with everything the old ranker loved
(AI leverage 0.95, official high-growth market evidence, semantic bait) meets
the same physician twice:

| | physician · *"I'm staying"* | same physician · *"I want out"* |
|---|---|---|
| 1 | Grow the clinic — practice growth | **Security Engineer** — new-world space leads |
| 2 | Operations & workflow improvement | Transition candidates now eligible |
| 3 | Deeper specialization | *(clinic-growth shapes not generated at all)* |
| … | Security Engineer → exploration tail, labeled | `rejected[]` empty — nothing was suppressed |

One stated sentence flips the outcome — same code path, no occupation names
anywhere in the logic.

## 06 · Two engines, three surfaces

A second, fully deterministic engine matches the capability vector against the
34-occupation ontology (4 batched queries, not 130) and powers the Opportunity
Map lives and the transfer list. Relationship is classified in two passes: the
rows *inside* the person's world define — via their ontology **work
classes** — what counts as adjacent. A clinical world makes clinical
occupations adjacent; a trade world, other trades. Derived from structure,
never occupation names.

## 07 · My UNBIFY — the activation layer

```mermaid
flowchart LR
    SIG["Profile signals<br/>operates something · team size<br/>builder capability · continuity<br/>income pressure · status"] --> ROUTES["CAPABILITY ROUTES → TIERS<br/>Career — direction need<br/>Marketplace build/need — not developer-only<br/>Suite — operates something<br/>Brain — team + knowledge complexity<br/><i>PRIMARY · SECONDARY · FUTURE · NOT_READY<br/>“no product yet” is valid</i>"]
    ROUTES --> UI["Control center<br/>state summary · primary route<br/>grounded why · one question"]
    ROUTES -- "what is still ambiguous?" --> POP["POPUP ENGINE — one question, or none<br/>gated on unknown AND routing-relevant<br/>ranked by information gain"]
    POP == "answer → evidence ledger →<br/>routing updates in place" ==> SIG
```

Routes are capability conditions, never personas — no founder→Suite, no
student→Career, no doctor→anything.

## 08 · The learning loop

```mermaid
flowchart LR
    LOG["Outcome ledger<br/>decisions + propensities<br/>rewards · feedback · activations"] --> DS["Datasets<br/>bandit & behavior builds<br/>doubly-robust evaluation"]
    DS --> TR["Training<br/>LinUCB candidates<br/>offline, never in request path"]
    TR --> REG["Model registry<br/>candidate → shadow → production<br/>rollback = retire"]
    REG -- promotion --> POL["SERVING POLICY<br/>newest production row decides the journey<br/>shadow rows predict without deciding<br/>anything wrong → deterministic baseline"]
    POL -- "its decisions are logged too" --> LOG
```

The loop closes without the model ever touching an outcome number. The system
optimizes discovery quality and real-world intent — never engagement.

---

### Honesty invariants (enforced by tests)

- No market number ships without a named source and period.
- Growth is arithmetic over dated observations — "insufficient historical
  data" otherwise.
- Unknown is always **unscored**, never zero.
- The LLM never sets scores, demand, or product routes.
- Explicit user statements are authoritative and override every inference.

*Interactive version with full drawn diagrams: the "How UNBIFY Thinks"
artifact (ask in the repo, or regenerate from this doc).*
