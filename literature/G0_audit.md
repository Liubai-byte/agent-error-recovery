# G0 Literature Audit — "When Does Adding a Recovery Mechanism Hurt?"

Date: 2026-12-24. Zero-cost audit (web search + arXiv abstracts/HTML only; no API spend, no code run).

## Question audited

Has anyone already done an isomorphic experiment, i.e. all of:
(a) multiple recovery mechanisms independently switchable in one harness with pairwise interaction measurement;
(b) interactions conditioned on fault attributes (explicit vs silent / observability);
(c) frozen source-optimal config transfer loss across fault compositions;
(d) an observable-attribute configuration-selection decision rule?

Plan mechanisms: D = diagnosis, R = retrieval of historical failure cases, V = verification with independent evidence, M = tool-reliability memory (secondary).
Primary hypotheses: D×R negative interaction (error amplification) under silent faults / low diagnosis confidence; D×V positive synergy under silent faults with independent evidence.

## Overall G0 verdict: **GAP NARROWED** (not gone, not untouched)

No paper found is isomorphic: none measures pre-registered pairwise interactions between
inference-time recovery mechanisms (D, R, V) **conditioned on manipulated fault observability**
(explicit vs silent), and none combines that with frozen-config transfer loss across fault
compositions plus an observable-attribute selection rule benchmarked against full-stack and
source-frozen configs cost-adjusted.

But the generic framing is taken, in pieces, by four papers. The claim must shrink exactly as follows:

**No longer claimable as novel:**
1. "Agent interventions interact rather than add / no configuration is best everywhere" — shown at
   scale by Jin et al., arXiv:2611.29290 (matched factorial: 9 benchmarks × 4 models × 4 skill
   conditions × 4 harness levels × 3 budgets, ~0.72M trajectories; abstract).
2. "Always-on / full-playbook failure knowledge hurts; expose it conditionally" — Sentry,
   arXiv:2610.02994 (§1, §2, §5.3 Table 4: persistent exposure 0.364→0.296 WebShop reward,
   0.651→0.599 Mind2Web completion); also DARC, arXiv:2608.11772 (broad playbook vs
   diagnosis-restricted admissible set).
3. "A frozen learned recovery artifact transfers" — Sentry frozen playbook to held-out tasks
   (§5.3 Table 4); EDGAR frozen Qwen-built memories+controller to a different backbone
   (arXiv:2612.05065, Table 3); Jin et al. frozen skills across models (abstract).
4. "Select the configuration/policy by diagnosis or a small pilot, cost-aware" — DARC freezes a
   verifier-selected success–cost policy per task family (abstract); EDGAR's learned controller
   selects recovery scope from diagnosis+budget+history (abstract, §3); Jin et al.'s 20-task pilot
   model switch beats always-stronger on performance and cost (abstract); Duan et al.
   arXiv:2610.36471 predict intervene-vs-wait.
5. "Recovery works mainly when the failure leaves a visible signal / silent faults behave
   differently" — Jin et al. (abstract: "a matched recovery repairs mainly failures that leave a
   visible error signal"); Kaynar et al. arXiv:2611.28341; Kraishan arXiv:2610.10062;
   Bench2Robust arXiv:2608.11977 (6 explicit vs 3 silent fault types).

**Surviving gap (the only defensible core claim):**
Pairwise interaction contrasts between independently switchable inference-time recovery
mechanisms — specifically D×R (predicted negative) and D×V (predicted positive) — estimated in
one paired harness, **conditioned on experimentally manipulated fault observability
(explicit vs silent) and diagnosis confidence**, plus (i) transfer loss of a frozen
source-fault-composition-optimal configuration when the fault composition shifts, and
(ii) an observable-attribute selection rule that must beat both full-stack and source-frozen
configurations cost-adjusted on held-out fault compositions. Every audited paper misses at
least two of {pairwise mechanism interaction, observability conditioning of that interaction,
frozen-config transfer loss across fault compositions, rule vs full-stack/source-frozen}.

Positioning consequence: the paper must be written as a *conditional-interference* study
against Jin et al. (factorial interactions, different axes), Sentry/DARC (conditional exposure /
selective admission, no interaction contrasts), and Bench2Robust (explicit/silent fault
taxonomy + a 2×2 of unlike interventions), not as "first to show recovery mechanisms can hurt /
interact / should be selected."

---

## Summary matrix

Legend: ● present, ◐ partial/adjacent, ○ absent (as far as verified). "Pairwise" = interaction
contrast estimated, not one-at-a-time ablation.

| Paper | Mechanisms | Switchable in 1 harness | Pairwise interactions | Conditioned on explicit vs silent | Frozen-config transfer loss | Decision rule | Verdict |
|---|---|---|---|---|---|---|---|
| Sentry 2610.02994 | D+R+V bundled | ◐ ablatable | ○ one-at-a-time (Table 3) | ○ | ◐ frozen playbook, held-out tasks | ◐ conditional exposure principle | Partially overlapping |
| EDGAR 2612.05065 | D+R+controller+ledger | ◐ ablatable | ○ one-at-a-time + fixed-scope (Table 4) | ○ | ◐ cross-backbone, frozen memories/controller (Table 3) | ● learned scope controller | Partially overlapping |
| Bench2Robust 2608.11977 | M (BTM) + RL training | ◐ 2×2 cells | ◐ 4 cells reported, no interaction contrast claimed | ● fault taxonomy; gains by error type | ◐ cross-domain policy transfer (detail unverified) | ○ | Partially overlapping |
| Jin et al. 2611.29290 | skills × harness × budget | ● factorial axes | ● skill×harness etc. | ◐ visible-signal failure label, not manipulated fault | ◐ frozen skill cross-model | ◐ pilot model switch | Partially overlapping (closest on design) |
| DARC 2608.11772 | diagnosis-restricted library + frozen policy | ◐ correct/generic/mismatched | ○ | ○ (task-family failure mode) | ◐ frozen policy, same family | ● admissible-set + success–cost policy | Partially overlapping |
| PALADIN 2509.25238 | trained recovery + exemplar retrieval | ○ | ○ | ○ | ◐ unseen APIs | ○ | Distinct |
| AgentDebug 2509.25370 / AgentDebugX 2607.18754 | D + corrective feedback / repair memory | ○ | ○ | ○ | ○ | ○ | Distinct |
| AgentTether 2607.06273 | D + repair memory + guarded intervention | ◐ post-run vs full | ○ incremental | ○ | ◐ cross-model repair | ◐ guarded intervention | Distinct (adjacent) |
| When to Intervene 2610.36471 | self-recovery prediction | ○ | ○ | ◐ error-type analysis | ○ | ◐ intervene/wait predictor | Distinct (adjacent) |
| When Tools Fail 2611.28341 | V monitor only | ○ single mechanism | ○ | ● fault-type outcomes | ○ | ○ | Distinct (adjacent) |
| Loud/Quiet 2610.10062 | none (prompt check) | ○ | ○ | ● loud vs quiet detection | ○ | ○ | Distinct |
| ReflectAgent | — | — | — | — | — | — | Unverified: no distinct paper found |

---

## Per-paper audit

### 1. Sentry — Ji, Lu, Zhang, Olukotun, arXiv:2610.02994
https://arxiv.org/html/2610.02994 ; code https://github.com/nuglifeleoji/Sentry (MIT, per repo search result).

- Mechanisms: detection/diagnosis of invalid actions, progress and reasoning-grounding failures
  (§3.1); retrieval of ≤k=5 matching lessons from an external evolving playbook (§3.2);
  recovery verification without task-reward access gating lesson admission (§3, abstract).
  I.e. D+R+V present but as one bundled layer, same model for agent/detector/verifier (§6 limitations).
- Switchable / pairwise: component ablations remove **one component at a time** (§5.3, Table 3:
  w/o hard repair, w/o soft repair, w/o intervention-need check, w/o self-evolution,
  w/o failure-specific retrieval, w/o recovery verification). No factorial cells, no interaction
  contrast. Retrieval-specificity ablations in §5.3 / Appendix A.6.4 are likewise one-axis.
- Fault attributes: failures are naturally occurring agent failures on WebShop/AppWorld/
  SWE-bench Lite/Mind2Web Replay; no explicit-vs-silent fault manipulation or conditioning found.
- Frozen transfer: frozen playbook (initialized on 50 tasks, updates off) evaluated on 50 disjoint
  tasks (§5.3, Table 4) — transfer of *knowledge* to held-out tasks, not transfer *loss* of a
  source-optimal mechanism configuration across fault compositions; no source-vs-target optimum gap.
- Decision rule: a design principle (conditionally expose failure knowledge; intervene only on
  diagnosed failure), not a learned/observable-attribute config-selection rule evaluated against
  full-stack and frozen alternatives. Relevant harm evidence: persistent full-playbook exposure
  hurts even with on-demand retrieval retained (Table 4); intervening without need-check drops
  WebShop below unassisted (§1: 0.136 vs 0.170).
- **Verdict: partially overlapping** — owns "full playbook / always-on hurts" and D+R+V bundling;
  does not measure mechanism×mechanism interaction or observability conditioning.

### 2. EDGAR — Yang et al., arXiv:2612.05065 (submitted 3 Dec 2026; WWW '27 per manuscript)
https://arxiv.org/abs/2612.05065?context=cs.MA ; HTML https://arxiv.org/html/2612.05065v1

- Mechanisms: verifier diagnosis at triggered checks, grounded by retrieved solved+failed
  training episodes (BM25Plus per secondary summary; abstract says episodes "guide a verifier in
  diagnosing"); execution dependency graph for revision candidates; persistent fact ledger;
  learned controller (PPO per secondary summary) choosing guided continuation / rollback /
  restart / reflective restart from diagnosis, remaining budget, prior recovery outcomes (abstract).
  Closest to D+R+selection; V here is the diagnosing verifier, not independent-evidence verification
  of a proposed recovery as in the plan — distinction unverified beyond abstract/§3 summaries.
- Switchable / pairwise: Table 4 (§4.4) component ablations + memory-matched fixed-scope controls;
  full EDGAR exceeds each single ablation (Fig. 3 caption). One-at-a-time + fixed-vs-adaptive scope;
  no pairwise interaction contrast found.
- Fault attributes: natural failures across ALFWorld/WebShop/CronQuestions/GAIA/FRAMES/ToolMaze;
  no explicit-vs-silent fault conditioning found.
- Frozen transfer: Qwen-built memories and controller transferred unchanged to Gemma-4-31B
  (§4.3, Table 3) — cross-backbone transfer, not fault-composition shift, and reported as retained
  lead rather than transfer loss vs target-optimal config.
- Decision rule: yes — learned recovery-scope controller; beats best fixed scope by only
  ~0.5–2.3 pp per column of Table 4 (secondary subtraction, arcanada.ai summary; treat as unverified
  arithmetic on authors' numbers). Rule selects *scope of revision*, not which of D/R/V/M to enable,
  and is not benchmarked against full-stack/source-frozen mechanism configs.
- Code/licence: unverified (not seen in searched material).
- **Verdict: partially overlapping** — owns diagnosis+retrieval+learned scope selection as a system;
  no interaction×observability experiment.

### 3. Bench2Robust — Chen et al., arXiv:2608.11977 (v2, 11 Oct 2026)
https://arxiv.org/abs/2608.11977

- Mechanisms: Bayesian Tool Memory (BTM: static fallback-tool map + recovery constraints +
  dynamic per-tool/error recovery statistics — closest to plan's M, prompt-side) and RL-trained
  recovery behaviour (training-time, not an inference-time switchable mechanism). No D, no R of
  failure cases, no V as separate mechanisms.
- Switchable / pairwise: held-out Retail 2×2 cells reported (abstract + summaries): base 20.1%,
  BTM-only 36.9% (+16.8pp), RL-only 26.4% (+6.3pp), RL+BTM 40.8% (+20.7pp), original tool set.
  All four cells exist, so an interaction is *computable* (≈ −2.4pp, subadditive; my arithmetic on
  reported means, not a contrast the paper is verified to report/test). BTM sub-ablations separate
  static structure vs online adaptation (contributions list).
- Fault attributes: yes for outcomes — 6 explicit-signal failures vs 3 silent corruptions
  (partial/stale/factual), scenario-controlled solvability S1 retry / S2 switch / S3 abstain
  (Fig. 1, §2). Contribution claim: BTM gains largest on several explicit errors, added RL gain
  larger on auth/schema and factual corruption — i.e. mechanism gains *described* by error type,
  but for M×RL-training, not D×R/D×V, and S3 abstention not scored for completion.
- Frozen transfer: Retail-trained policy evaluated on other domains (Airline-3I/BFCL/Telecom per
  secondary summary — detail unverified); no source-optimal config frozen and its loss quantified
  against target-optimal under shifted fault composition.
- Decision rule: none found.
- Code/licence: unverified.
- **Verdict: partially overlapping** — owns explicit/silent fault taxonomy in a recovery benchmark
  and a 2×2 of unlike interventions; mechanisms and estimand differ from the plan.

### 4. Which Failure Does an Intervention Repair? — Jin et al., arXiv:2611.29290 (v2, 2 Dec 2026)
https://arxiv.org/abs/2611.29290 — **closest design neighbour; audit based on abstract + secondary summaries, full text not verified section-by-section.**

- Mechanisms/axes: skill conditions (incl. self-evolving skills), harness levels, inference budget,
  model — general agent interventions, not D/R/V recovery mechanisms. A "matched recovery" /
  feedback condition exists within harness levels (exact composition unverified; secondary summary
  says one level mixes error feedback with ≤3 retries).
- Switchable / pairwise: yes — matched factorial, one axis changed at a time on matched tasks,
  ~0.72M trajectories (abstract; secondary summaries say ~0.9M — discrepancy unverified).
  Headline: interventions interact rather than add; harness can absorb a skill's gain, rescue a
  skill-caused failure, or leave it intact (abstract). Example (secondary): an 18-word SQuAD skill
  adds 66.2pp under minimal harness vs 2.2pp under execution feedback.
- Fault attributes: failures labelled post hoc (missing knowledge vs execution error; visible
  error signal vs not); "matched recovery repairs mainly failures that leave a visible error
  signal" (abstract). This is conditioning on observed failure type, **not** on manipulated
  explicit-vs-silent fault injection, and not an interaction×observability contrast for D/R/V.
- Frozen transfer: self-evolving skills "break when moved to another model" (abstract) — frozen
  artifact cross-model fragility, not config transfer loss across fault compositions.
- Decision rule: benchmark-level switch to the model favoured by a 20-task labelled pilot beats
  always-stronger on performance and cost (abstract) — a pilot-based *model* switch, not an
  observable-attribute per-episode recovery-config rule vs full-stack/source-frozen.
- Code/licence: unverified.
- **Verdict: partially overlapping (most threatening)** — kills any generic "first factorial
  interaction study of agent interventions" claim; axes, fault manipulation, and estimands differ.

### 5. DARC / Diagnosis Before Recovery — Wang et al., arXiv:2608.11772
https://arxiv.org/abs/2608.11772

- Mechanisms: development-set failure profiling per task family; pruning a shared recovery
  library to an admissible intervention set; freezing a verifier-selected success–cost policy
  (ordered fallback cascade) for deployment (abstract). Interventions include action guards,
  procedural knowledge, retrieval budgets (secondary summary) — a library, not D/R/V as
  independently toggled factors.
- Switchable / pairwise: ablations compare correct vs generic vs mismatched recovery policies and
  diagnosis-restricted vs full-library cascade (abstract; §6 Table 14 per search result: matched
  accuracy with 40 vs 400 candidate policies on ALFWorld). No pairwise mechanism interaction.
- Fault attributes: conditioning is on task-family dominant failure mode (action validity /
  procedural breadth / format precision across ALFWorld/AppWorld/XBRL Finance), not explicit vs
  silent faults within a task distribution.
- Frozen transfer: policy frozen before test within the same task family; no cross-composition
  transfer-loss measurement found.
- Decision rule: yes, at task-family level (admissible set + cost-aware frozen cascade), shown to
  beat broad playbooks with fewer steps/retrieval (abstract). Not per-episode observable-attribute
  selection among D/R/V configs, not vs source-frozen config under composition shift.
- Code/licence: unverified.
- **Verdict: partially overlapping** — owns "diagnose, restrict admissible recoveries, freeze a
  cost-aware policy; broad playbook interferes" at family level; no interaction contrasts.

### 6. PALADIN — Vuddanti et al., arXiv:2509.25238
https://arxiv.org/abs/2509.25238v1

- Trained recovery (50k+ failure-injected trajectories, LoRA) + inference-time retrieval from 55+
  curated failure exemplars (abstract). Single system vs baselines (CRITIC etc.); no switchable
  mechanism factorial, no explicit/silent conditioning verified, no config rule. Transfer claim is
  95.2% recovery retention on unseen tool APIs (abstract), not frozen-config loss.
- Code/licence: unverified.
- **Verdict: distinct** — a recovery *method* paper; relevant as R-mechanism prior art only.

### 7. AgentDebug — Zhu et al., arXiv:2509.25370; AgentDebugX — arXiv:2607.18754
https://arxiv.org/abs/2509.25370 ; https://arxiv.org/abs/2607.18754

- AgentDebug: AgentErrorTaxonomy + AgentErrorBench + root-cause diagnosis with corrective
  feedback and iterative re-execution (abstract). AgentDebugX: Detect–Attribute–Recover–Rerun
  toolkit, DeepDebug diagnosis, opt-in Error Hub debugging memory (abstract).
- No independently switchable D/R/V, no pairwise interactions, no explicit/silent fault
  conditioning, no frozen-config transfer loss, no selection rule found in abstracts.
- Code: AgentDebug repo promised in abstract (github.com/ulab-uiuc/AgentDebug); AgentDebugX
  described as open-source; licences unverified.
- **Verdict: distinct** — diagnosis/attribution prior art (D), not an interaction study.

### 8. AgentTether — Zhao et al., arXiv:2607.06273
https://arxiv.org/abs/2607.06273

- Graph-guided post-run diagnosis + cross-iteration Repair Memory + optional guarded runtime
  intervention (abstract). Post-run-only vs full comparison (secondary table: 60.16% vs 69.11%
  overall repair) is an incremental add-one contrast, not pairwise interaction; guidance-decay /
  over-control hurt cases noted in secondary summary. Cross-model transfer on Banking (abstract).
  No explicit/silent conditioning, no config-selection rule vs full-stack/frozen.
- Code/licence: unverified.
- **Verdict: distinct (adjacent)** — D+memory+intervention system; hurt-case analysis is relevant
  motivation, not the estimand.

### 9. When to Intervene? — Duan et al., arXiv:2610.36471
https://arxiv.org/html/2610.36471

- Empirical study of self-recovery (ReInBench: 1,259 traces, 1,403 error events, 725 self-recover)
  + ReCoF predictor of whether an error will self-recover, to inform intervene-vs-wait (abstract).
- Decision rule is a *prediction* evaluated on Macro-F1 (+9.02% relative, abstract); downstream
  task-success effect of acting on it is not established in the abstract (secondary review claims
  no downstream test — unverified against full text). No recovery mechanisms toggled, no pairwise
  interactions, error-type analysis is observational.
- Code/data: site linked in abstract (method-notes.github.io/ReCoF); licence unverified.
- **Verdict: distinct (adjacent)** — owns intervene/wait prediction framing.

### 10. When Tools Fail, Agents Fabricate — Kaynar, Yan, Kingsford, arXiv:2611.28341
https://arxiv.org/abs/2611.28341v1 ; code github.com/Kingsford-Group/RetryRealistic (licence unverified)

- Fault-injection testbed (9 fault types, 30 tasks, 2,100 faulted runs); silent fabrication
  6–26%, partial-data faults drive fabrication up to 38%, "silent ingestion" mechanism; a single
  verification-first Monitor raises correct recovery 45.6%→56.3%, cuts fabrication 17.3%→10.8%
  (abstract). One mechanism (V-like monitor) on/off, conditioned descriptively on fault type.
- No D/R toggles, no pairwise interaction, no transfer loss, no selection rule.
- **Verdict: distinct (adjacent)** — strong prior for silent-fault harm + V main effect; makes a
  bare D×V "verification helps under silent faults" main-effect claim unnovel — the plan's novelty
  must be the *interaction* (D×V synergy vs D alone and V alone), not V helping.

### 11. Loud Failures, Quiet Failures — Kraishan, arXiv:2610.10062
https://arxiv.org/abs/2610.10062

- Fault injection on BFCL multi-turn (4 faults: timeout, missing tool, schema drift = loud;
  silent corruption = quiet; 1,920 trials, 6 models). Detection 91.3% explicit vs 58.8% plausible
  wrong value vs 26.8% clean (abstract). A prompt line asking agents to check results did not move
  detection (abstract). No recovery mechanism system, no interactions, no rule.
- Code/licence: unverified.
- **Verdict: distinct** — observability-conditioning prior art for *detection*, not recovery config.

### 12. ReflectAgent — unverified
No distinct arXiv paper under this name was found in search; nearest hits were Agent-Reflex
(arXiv:2610.17953, **withdrawn** 21 Dec 2026 per arXiv page — do not cite as prior art without
checking) and generic Reflexion-pattern repos. Marked unverified; if the plan's reference meant a
specific paper, it needs an arXiv ID before G1.

---

## Adversarial notes / what would kill the remaining gap

- One-at-a-time ablations (Sentry Table 3, EDGAR Table 4) are **not** pairwise interactions:
  they cannot distinguish "R hurts only when D is wrong" from additive main effects. The plan's
  factorial contrast is genuinely absent there.
- "Full playbook hurts" (Sentry Table 4, DARC) is **not** D×R error amplification: it is an
  exposure/admissibility effect averaged over naturally occurring failures, with no silent-fault
  or diagnosis-confidence conditioning. The plan must not re-claim it; it should cite it as the
  phenomenon whose *mechanism* (conditional interaction) is untested.
- Jin et al. is the reviewer-risk paper: a reviewer can reasonably say "factorial interactions +
  visible-signal conditioning + pilot selection already done." Defence must be estimand-level:
  manipulated fault observability × named recovery mechanisms, pre-registered directional
  contrasts, transfer loss across fault compositions, rule vs full-stack/source-frozen.
  Full-text check of Jin et al. (harness-level definitions, any recovery×signal interaction table)
  is required before locking claims — this audit verified abstract + secondary summaries only.
- Bench2Robust's 2×2 means "two recovery interventions, separately and together, by error type"
  also exists in weak form. Defence: RL training is not an inference-time switchable mechanism,
  BTM is M not D/R/V, and no interaction contrast or selection rule is reported (as verified).
- If D×R / D×V interactions turn out not to differ between explicit and silent faults, the
  surviving gap collapses into Jin/Sentry/DARC territory — the observability conditioning is
  load-bearing for novelty, not decoration. Pre-register it as primary.

## Unverified items
- Full texts of Jin et al. 2611.29290, EDGAR §3–4 beyond abstract/Table captions, DARC beyond
  abstract/search excerpts, Bench2Robust v2 tables beyond abstract/contributions.
- Code/licence for EDGAR, Bench2Robust, DARC, Jin et al., PALADIN, AgentTether, Loud/Quiet.
- ReflectAgent identity. Agent-Reflex withdrawal status taken from arXiv search result.
