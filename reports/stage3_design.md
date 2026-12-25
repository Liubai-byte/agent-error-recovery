# Stage 3 Design (pre-registered, awaiting user approval — 2026-12-24)

Status: NOT approved to run. Validation spend for the fixes below was
~¥0.026 (cap ¥2). This document requests approval for the run in §6.

## 1. What was fixed since Stage 2

### 1.1 Decoding honesty (temperature=0 was fictitious)
Official DeepSeek docs (checked 2026-12-24,
api-docs.deepseek.com/api/create-response/ + thinking-mode guide):
temperature has **no effect in thinking mode**; the clamped parameter
is **top_p** (deepseek-flash thinking: default 1.0, values <0.95 treated
as 0.95; non-thinking: top_p fixed 1.0 ignored, temperature operative).
Correction to bug audit wording: Stage 2 sampling was thinking-on with
top_p default 1.0, not "temperature clamped to 0.95".

Chosen regime (implemented in `ds_client.py` / `run_stage2.py`):
- Agent: thinking **enabled**, reasoning_effort high, top_p requested
  0.95 (the effective floor = least random available), temperature
  field omitted. Stochastic; no determinism claim.
- Diagnosis: thinking disabled, temperature 0, JSON mode (validated
  30/30 parse; non-thinking temp-0 repeated identical output 3/3 on a
  probe prompt).
- Seed: API **accepts** a seed field (probe 2026-12-24) but its effect
  is unverified; deliberately **not sent** for agent reps so reps remain
  independent samples. `rep`/`rep_seed` recorded as design labels;
  requested vs effective decoding recorded per episode.
- Probe evidence (`results/fix_validation/validation.jsonl`): thinking
  top_p=0.95 same prompt ×3 → 3 different numbers; non-thinking temp=0
  ×3 → identical. Cost of all validation ≈ ¥0.026.

### 1.2 V = independent evidence (was: restating the trigger)
`verify_independent()`: on trigger, V probes the **alternative
candidate tool** through the simulator (new channel), compares
overlapping non-volatile fields, verdict inconsistent / consistent /
unknown from the probe comparison only. Detector reasons are logged
separately as `trigger_reasons`, never as verdict evidence.
- Probe calls are logged in `probe_log`, **excluded from
  path-completion credit** (V must not get free progress; the agent
  must still call the alternative itself). Probe of the victim tool is
  refused (not independent; could consume a transient fault). Probe
  does not trigger first-touch victim assignment.
- Cost: probe is a simulator tool call (no LLM tokens); in deployment
  terms it is one extra tool call, counted in `probe_calls`. The
  verdict note adds prompt tokens to later agent turns (already in
  episode usage).
- Mock verification over all 100 C2 tasks: silent perturbed suspect →
  inconsistent 94/100 (P3 and P4 each), unknown 6/100; clean suspect →
  consistent 94/100, **false-inconsistent 0/100** (after excluding
  status/operation vocabularies that legitimately differ across
  alternative tools; before exclusion false-inconsistent was 16/100).
  Explicit-error suspect → inconsistent 100/100 (alt channel works).
- Paid end-to-end: 4 episodes (V, D+V × P3/P4), V triggered once
  (fault hit 1/4 — agent skipped the candidate step entirely in the
  other 3, the known no-hit stratum), verdict inconsistent with probe
  evidence cited. D+V episode succeeded.

### 1.3 Detector v2 (generic rules, held-out-style acceptance)
Rules rewritten as generic plausibility checks only (no task/tool/
corruption references): bounded fields, negative non-negative fields,
ordered time/date pairs (incl. embedded text dates), arithmetic
consistency (unit_price×qty, amount+fee, subtotal+tax, temperature
conversion, text statistics), count-vs-list-length, placeholder IDs,
origin=destination, contradictory status phrasing, invalid calendar
dates, contact-channel/value shape, embedded-JSON stock/status, etc.
Acceptance target stated for v2: silent detection ≥85% at clean
FP ≤5%. Offline results (`harness/eval_detector.py`, unique outputs):

| split | explicit P1/P2 | silent P3 | silent P4 | clean FP |
|---|---|---|---|---|
| C1 | 100% | 87/100 | 85/100 | 1.3% |
| C2 | 100% | 167/200 | 170/200 | 1.8% |
| silent overall | — | **509/600 = 84.8%** | | ~1.6% |

Per corruption type (C1+C2 silent): tool_leakage 42/42, temporal
42/44, missing fields 61/64, physics 40/44, logic 31/36, internal
42/54, fact 36/44, statistical 53/76, irrelevant 32/48.
Caveat: v2 rules were informed by inspecting misses across C1+C2, so
84.8% is not a pristine held-out estimate (task-parity splits: even
85.7%, odd 84.0%). Detector coverage by stratum is a **reported
metric** in Stage 3, with a coverage floor in kill criteria (§5).
Remaining misses are mostly plausible-but-wrong values only
contradictable against task context (irrelevant/statistical) — a
diagnosis-scan trigger is the alternative if coverage must rise, at
extra call cost and changed comparability; not adopted now.

### 1.4 Scoring (partial)
Primary endpoint unchanged (path completion) for comparability.
Added secondary `strict_arg_success` (every path tool called cleanly
with reference-matching arguments; probes excluded). Offline rescoring
of Stage 2: success counts drop sharply (Base 22→4, D 25→7, R 18→4,
V 26→9, D+R 22→5, D+V 18→5 of 40) — reference-argument exactness is
very strict (legitimate argument variation exists), so it is a
sensitivity endpoint, not primary. Answer-content check feasibility:
119/131 Stage-2 successes contain ≥1 clean numeric value in the final
answer; a key-value answer check will be logged in Stage 3 as a
third endpoint. Formal paper endpoint still needs a decision.

## 2. Hypotheses (unchanged primaries, now testable as stated)
- H1: D×R interaction negative under silent faults (error amplification).
- H2: D×V interaction positive under silent faults (independent-evidence
  correction — now that V actually has independent evidence).
- Core claim: observability contrast (interaction_silent −
  interaction_explicit) ≠ 0 in the predicted direction per pair.
Stage-2 direction reversal occurred under broken D (44% parse failure,
concentrated in silent) and fake V; it is exploratory only and does
not replace H1/H2.

## 3. Units and scale
- C2 all 100 base tasks × P1–P4 (explicit/silent × transient/permanent)
  × 6 configs (Base/D/R/V/D+R/D+V) × **3 reps** = **7,200 episodes**.
  Reps address sampling noise (thinking-mode stochasticity); base tasks
  address cluster variance — sizing by tasks first: Stage-2 per-task
  contrast SD ≈0.84 (D×R) / 0.91 (D×V) at 1 rep. At 100 tasks, 1 rep:
  contrast SE ≈0.09, 95% CI half-width ≈17–18pp. 3 reps shrink the
  rep-noise component (unknown share; optimistic bound half-width
  ≈10pp if all noise were rep noise). This stage therefore estimates
  the contrast to roughly ±10–18pp — enough to kill or credibly
  continue, not to prove a 5pp effect (that needs ~2,400 base tasks).
- Optional Stage 3b (separate approval): C3 100 tasks (HF dataset
  Apache-2.0, same licence as C2; not yet downloaded; C3 = N-to-N
  multi-path, harness adaptation needed) doubling tasks to 200.
  C1 lacks alternative-tool structure (no first-touch/probe), excluded.
- Order shuffled with recorded seed; reps interleaved; checkpoint/
  resume per episode as before; off-peak only; flash only.

## 4. Cost
Measured Stage-2 cost ≈¥0.0098/episode; diagnosis fix + V probe add
little (probe = no LLM tokens). 7,200 eps ≈ **¥71** estimated.
**Budget request: cap ¥90**, breaker stops new episodes at ¥85 est.,
with an **early checkpoint report after 25% (1,800 eps)**: trigger
coverage by stratum, diagnosis parse-failure rate by stratum, V verdict
distribution, fault-hit rate, spend vs estimate — continue only if
§5 floors hold. Balance ~¥25.09: top-up needed before/at checkpoint.

## 5. Kill / stop criteria (pre-registered)
- Detector silent coverage <75% live, or diagnosis parse failure >5%
  in either stratum → stop, fix, do not burn the rest.
- V unknown verdicts >30% of V triggers → V channel not viable as
  designed; stop and redesign/relabel.
- Final: if both observability-contrast 95% CIs are centred near 0
  and exclude ±15pp, core claim is dead at meaningful magnitude —
  stop this line. If a contrast CI excludes 0 in predicted direction,
  proceed to formal-scale design (more tasks/benchmarks).
- 429/402 → stop paid calls, save, report (as before).

## 6. Approval requested
Run Stage 3 as above: 7,200 episodes, cap ¥90, 25% checkpoint.
Alternatives: 2 reps (4,800 eps, ~¥47, wider CIs) or C2-only 1 rep
(2,400 eps, ~¥24, CI half-width ~17pp — likely inconclusive again).

## 7. Comparability vs Stage 2
Not directly comparable: diagnosis format/quality, agent max_tokens
800→4096, V redesign, detector v2, decoding regime recorded honestly
(top_p 0.95 vs default 1.0). Stage 2 is a contaminated pilot; Stage 3
is the first clean measurement. State this in any write-up.

## 8. Still not fixed
R retrieval quality (templated cases, same-kind match 98/148) — D×R
still risks strawman criticism; parallel-call switch counting;
primary endpoint argument/answer validity (§1.4); detector coverage
ceiling ~85% silent; single model (flash) / single benchmark family.
