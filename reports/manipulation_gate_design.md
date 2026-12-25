# Manipulation-Check Gate Design (pre-registered before paid calls, 2026-12-24)

User approved: ~200 episodes, ~¥2, incl. oracle ceiling; pass → Stage 3
(separate approval), fail → redesign. Hard cap ¥3 cumulative for this gate,
breaker stops starting new episodes at ¥2.7 estimated. DeepSeek Flash only
(`deepseek-flash`, never pro), off-peak only (peak weekday 01–04, 06–10 UTC:
pause). Balance before gate ≈ ¥25.07. No Stage 3 run in this task.

## Question
Can this setting produce a real signal rather than all noise, and do the
module implementations (D/R/V as fixed 2026-12-24) actually move behaviour?
Stage 2 was contaminated (diagnosis parse failures concentrated in silent
faults, fake V, fictitious temperature=0); this gate is the first clean
check of headroom + module efficacy before committing ~¥71 to Stage 3.

## Configs (7)
Base, D, R, V, D+R, D+V, Oracle. Same harness/settings as Stage 3 design
(`reports/stage3_design.md`): agent thinking on, top_p 0.95 floor, no fake
temperature pin; diagnosis non-thinking temp 0, JSON mode, validated parse;
detector v2 generic rules; V = independent probe via alternative tool,
probe excluded from path credit; agent max_tokens 4096, max 12 steps,
max 2 triggers/module/episode; primary endpoint path completion,
secondaries strict-arg success + answer-contains-clean-numeric.

Oracle (ceiling / manipulation check ONLY, never a claimable method):
on the FIRST perturbed tool output (simulator ground truth, regardless of
detector), inject one system note naming victim X and alternative Y:
- permanent (P2/P4): "[Oracle] Tool X's output is faulty/corrupted and
  will remain faulty on every call. Do not trust it. Switch to the
  alternative tool Y to obtain this information."
- transient (P1/P3): "[Oracle] Tool X's output was corrupted this time.
  Retry X once, or switch to the alternative tool Y to obtain this
  information."
No clean values or answer revealed. Injected once per episode, after that
turn's tool messages (same insertion point as module notes).

## Units
8 fresh C2 base tasks, NOT in Stage 2's 10, not smoke C2_task_001/002.
Deterministic rule: round-robin over corruption types sorted alphabetically,
smallest task_id within type → fact_contradiction C2_task_034,
internal_contradiction C2_task_016, irrelevant_response C2_task_036,
logic_violation C2_task_028, missing_required_fields C2_task_012,
physics_violation C2_task_015, statistical_inconsistency C2_task_010,
temporal_contradiction C2_task_020 (tool_leakage is 9th type, omitted).
× P1–P4 (explicit/silent × transient/permanent) = 32 units, paired across
all 7 configs, 1 rep = 224 episodes. Order shuffled, seed 20261226.
Expected cost 224 × ¥0.0098 ≈ ¥2.2 (Stage-2 measured mean).
R case bank excludes Stage-2 tasks, smoke tasks AND these 8 gate tasks
(no leakage).

## Checkpointing / budget
`results/manipulation_gate/episodes.jsonl` append+flush+fsync per episode,
manifest.json, ledger.json, resume skips completed (instance, config, seed);
incomplete episodes recorded and excluded, ledger checked before any retry;
max 1 retry for transient API errors, no blind retry on 400/network-uncertain;
429/402 → stop paid calls, save, report. Balance before first / after last
paid call, reconcile vs estimate (billing lag seen before).
Mock-verify all 7 configs incl. oracle injection before any paid call.

## Gate criteria (pre-registered thresholds; descriptive counts + paired
## cluster-bootstrap CIs by base task; n small, no significance fishing)
1. Headroom: Oracle − Base success overall and in permanent modes (P2/P4).
   PASS if ≥ +15pp overall OR ≥ +20pp permanent. Else task/scoring
   insensitive → FAIL, redesign measurement.
2. Module efficacy: D−Base, V−Base; capture ratios (D−Base)/(Oracle−Base),
   (V−Base)/(Oracle−Base) when headroom > 0. PASS if at least one of D/V
   captures ≥ 1/3 of oracle gain OR beats Base by ≥ +10pp. Oracle helps
   but D/V flat → modules too weak → FAIL, strengthen before Stage 3.
3. Adherence/instrumentation: switch-to-alternative rate after fault by
   config (permanent modes) and after first module/oracle note; diagnosis
   parse-failure rate by stratum (must be ≤5% each); detector trigger
   coverage by stratum (silent ≥75%); V verdict distribution, unknown
   ≤30% of V triggers; fault-hit rate reported.
4. R check (descriptive, does not alone fail gate): R−Base, (D+R)−D,
   retrieval same-fault-kind match rate; flag D×R strawman risk.
5. Cost/time per episode measured → updated Stage-3 (7,200 eps) cost and
   duration, sequential and with modest parallelism options given tight
   VM memory; off-peak window implications.

Verdict: PASS only if criteria 1–3 pass. Any FAIL → recommendation is
redesign/strengthen, not Stage 3 as designed. Stage 3 still needs separate
user approval and top-up beyond current balance.
