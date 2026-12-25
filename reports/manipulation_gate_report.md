# Manipulation-Check Gate Report (2026-12-24)

Design: `reports/manipulation_gate_design.md` (pre-registered).
224/224 episodes completed, 0 incomplete. Estimated spend ¥2.51
(cap ¥3, breaker ¥2.7 not hit); balance ¥25.07 → ¥22.92 (delta ¥2.15,
billing lag as before). Flash only, off-peak, sequential, 47.0 min wall.

## Verdict: FAIL — do not run Stage 3 as designed

Instrumentation is now clean, but the measurement has almost no headroom
on these tasks: Base already succeeds 72% and already switches tools
after permanent faults 93% of the time. Even a ground-truth oracle does
not beat Base overall. Failures are dominated by task-level downstream
step omission, not by fault recovery. Spending ~¥81 on 7,200 episodes
of this design would mostly measure task heterogeneity + sampling noise.

## Success by config (32 eps each; explicit/silent/permanent/transient 16 each)

| config | all | expl | sil | perm | trans | strict-arg | ans-num |
|---|---|---|---|---|---|---|---|
| Base | 23/32 72% | 12/16 | 11/16 | 11/16 | 12/16 | 8/32 | 28/32 |
| D | 22/32 69% | 12/16 | 10/16 | 10/16 | 12/16 | 8/32 | 28/32 |
| R | 24/32 75% | 12/16 | 12/16 | 12/16 | 12/16 | 8/32 | 28/32 |
| V | 23/32 72% | 12/16 | 11/16 | 12/16 | 11/16 | 8/32 | 28/32 |
| D+R | 24/32 75% | 12/16 | 12/16 | 12/16 | 12/16 | 7/32 | 28/32 |
| D+V | 26/32 81% | 14/16 | 12/16 | 12/16 | 14/16 | 8/32 | 28/32 |
| Oracle | 23/32 72% | 12/16 | 11/16 | 13/16 | 10/16 | 7/32 | 28/32 |

## Criterion 1 — headroom: FAIL
Oracle−Base overall +0.0pp, 95% CI [−18.8, +18.8] (paired cluster
bootstrap by base task); permanent +12.5pp [+0.0, +31.2]; silent +0.0pp
[−25.0, +31.2]. Thresholds were ≥+15pp overall or ≥+20pp permanent.
Oracle helps only in permanent modes and even there below threshold;
in transient modes oracle is worse than Base (10/16 vs 12/16), plausibly
because the note pushes switching when a simple retry would recover.

## Criterion 2 — module efficacy: FAIL (as pre-registered)
D−Base −3.1pp [−12.5, +6.2]; V−Base +0.0pp [−12.5, +15.6];
R−Base +3.1pp; D+R−Base +3.1pp; D+V−Base +9.4pp [−12.5, +31.2].
Neither D nor V alone captures ≥1/3 of oracle gain (oracle gain ≈ 0, so
capture ratio is undefined/meaningless) nor beats Base by ≥10pp.
D+V is descriptively best (+9.4pp) but CI is wide and it was not the
pre-registered efficacy criterion. Note the failure is partly inherited
from criterion 1: with no headroom, capture cannot be demonstrated.

## Criterion 3 — adherence / instrumentation: PASS
- Switch after permanent fault (fault-hit eps): Base 13/14=93%,
  D 12/14, R 14/14, V 14/14, D+R 13/14, D+V 14/15, Oracle 15/15.
  Adherence after first note (permanent): 85–100% all configs.
  Problem: Base adherence is already at ceiling — modules have almost
  no behaviour left to change on this endpoint.
- Diagnosis parse failure: explicit 0/45, silent 0/51 (≤5% required).
  The parse fix holds live.
- Detector coverage (perturbed calls): explicit 104/104=100%,
  silent 106/121=87.6% (≥75% required); clean-call FP 1/1401=0.1%.
  Silent fault-hit episodes with ≥1 module trigger: 63/73=86.3%.
- V verdicts: inconsistent 51, unknown 7 (12.1% ≤30%), consistent 0
  (V only triggers on detector anomaly, so consistent is rare by design).
- Fault-hit rate 202/224=90.2%. All 22 no-hit episodes failed (agent
  skipped the candidate step; path incomplete).

## Criterion 4 — R check
R−Base +3.1pp, (D+R)−D +6.2pp [0.0, +15.6]; retrieval same fault-kind
78/124=63%, same mode 48/124=39%. R is not harmful here (unlike Stage 2),
but retrieval match quality is still weak; D×R strawman risk remains.

## Why failures happen (the real finding)
59 failures: 47/59 from just 2 of 8 tasks (C2_task_028: 24/28 eps fail;
C2_task_010: 23/28 fail), while 4 tasks succeed 28/28 in every config
incl. Base. Failure mode is downstream step omission (agent stops before
`get_field_value` / `submit_order` / `generate_payment_invoice`), not
failure to switch away from the faulty tool. Path-completion success on
C2 is therefore mostly a task-difficulty/step-completion measure with a
small fault-recovery component. Interaction contrasts on this endpoint
will be diluted by task heterogeneity; 100 tasks × 3 reps does not fix
an endpoint whose variance is mostly non-fault variance.

## Criterion 5 — cost/time, updated Stage 3 projection
Mean ¥0.0112/ep (median ¥0.0103), wall mean 12.6s/ep sequential.
Stage 3 (7,200 eps, 6 configs): ≈¥81 (not ¥71 — output-cap and trigger
increases raised unit cost ~13%), sequential ≈25.3h wall; concurrency 4
≈6.3h, 8 ≈3.2h if API rate limits and tight VM memory (~0.4GiB
available) allow — untested, would need a concurrency safety check.
Off-peak-only windows stretch calendar time further. Balance ¥22.92:
top-up needed regardless.

## Recommendation
Do NOT proceed to Stage 3 as designed. Redesign measurement first, in
order of leverage:
1. Endpoint with headroom: score fault-recovery specifically (e.g.
   success conditional on fault hit + downstream steps completed, or
   answer correctness on the fault-affected quantity), and/or select
   tasks where Base permanent-fault success is mid-range (screen tasks
   with Base-only runs; drop always-pass/always-fail tasks). Oracle
   headroom ≥15pp should be re-demonstrated on the redesigned endpoint
   before any large run.
2. Consider harder fault regimes where Base switching is not already
   93% (e.g. silent permanent with plausible values, no alternative
   tool / costly alternative, multi-fault), since conditional
   interference needs a regime where recovery behaviour actually varies.
3. Keep the fixed instrumentation (parse, detector, V probe, decoding
   honesty) — criterion 3 passing means the harness is no longer the
   bottleneck; the endpoint/task selection is.
4. D+V descriptive +9.4pp is a hypothesis to retest on a sensitive
   endpoint, not evidence.

Files: design `reports/manipulation_gate_design.md`, analysis
`reports/manipulation_gate_analysis.txt`, raw
`results/manipulation_gate/episodes.jsonl` (224 completed),
`results/manipulation_gate/ledger.json`,
`results/manipulation_gate/manifest.json`, runners
`harness/run_manipulation_gate.py`, `harness/analyze_manipulation_gate.py`.
Stage 3 needs separate user approval and top-up; not run.
