# Stage 2 Report (2026-12-24)

240/240 episodes completed, 0 incomplete, no API errors. Est. spend ¥2.347
(cap ¥5); balance ¥27.25 → ¥25.24 (delta ¥2.01, billing lag as in Stage 1).
Design: reports/stage2_design.md. Analysis: reports/stage2_analysis.txt,
harness/analyze_stage2.py. Raw: results/stage2/episodes.jsonl (+manifest,
ledger, run.log, episodes_mock.jsonl).

## Fixes verified (mock, before paid calls)
First-touch fault-hit 240/240 mock; 209/240 (87%) in real run (misses =
agent never called either candidate; those episodes all failed path
completion, 0/31). Detector on stored perturbed outputs: explicit 40/40,
silent 38/40; clean-output FP 8/268 (3%). Module events mostly on perturbed
calls (D 123/135, R 83/92, V 77/84).

## Success counts (n=10/cell, 20 explicit / 20 silent per config)
Base 11/20 exp, 11/20 sil; D 12, 13; R 11, 7; V 14, 12; D+R 10, 12;
D+V 9, 9. Overall: V 26/40, D 25/40, Base 22/40, D+R 22/40, R 18/40, D+V 18/40.

## Interactions (pp, 95% cluster-bootstrap CI over 10 base tasks)
- D×R overall +2.5 [-27.5, +30]; explicit -10 [-60, +35];
  silent +15 [-10, +45]; contrast silent-explicit +25 [-25, +80].
- D×V overall -27.5 [-45, -10]; explicit -30 [-70, +10];
  silent -25 [-55, 0]; contrast +5 [-55, +60].
Directions are OPPOSITE to pre-registered predictions (D×R negative under
silent, D×V positive under silent). CIs are very wide (55-115pp): this pilot
rules out almost nothing except a large positive D×V overall. The
observability contrast — the core claim — is estimated at +25pp (D×R) and
+5pp (D×V) with CIs spanning large negative to large positive values.

## Behaviour
Permanent faults: success Base 8/20, D 12/20, R 8/20, V 12/20, D+R 10/20,
D+V 8/20; switch-after-fault 12-16/20 per config (D+R highest 16/20) —
switching improved vs Stage 1 smoke (0/8 success) under first-touch +
broader triggers, but success does not follow switching for D+R/D+V.
D confidence mean 0.92 (explicit 0.91, silent 0.93) — diagnosis is
overconfident under silent faults, consistent with the error-amplification
story, but D×R point estimate went the other way.
Implementation flaw: 60/135 diagnosis outputs unparsed (empty/truncated
JSON at max_tokens=300), so D notes often carried raw text. Fix before any
formal run (raise diagnosis max_tokens / JSON mode / retry parse).

## Cost / formal sizing
¥0.0098/episode avg (Base ¥0.0086 … D+R ¥0.0108). Per-task SD of silent
interaction ≈0.45-0.46 → ~640 base tasks (~15k episodes, ~¥150) for 5pp
silent interaction at 80% power; observability contrast SD ≈0.84-0.91 →
~2,200-2,600 base tasks (~54-62k episodes, ~¥530-610) — more base tasks
than ToolMaze C2 has (100), so a formal contrast test needs C1+C3+C4 and/or
a second benchmark, more seeds per task (reduces within-task variance), or
a larger target effect. Assumptions: same design/variance, off-peak.

## Recommendation
Do not proceed to a formal run on current module implementations. The
pilot neither confirms nor kills the observability claim (CIs too wide),
but both primary directions came out opposite to prediction and D+V
overall interference is the only estimate whose CI excludes 0 — if real,
the paper story flips to "diagnosis+verification interfere" rather than
evidence correction. Cheapest next step if continuing: fix diagnosis
parsing, then a larger paired run across more base tasks (e.g. all 100 C2
tasks × P3/P4 + P1/P2 subset) sized from measured variance, with the
flipped-direction hypotheses pre-registered as exploratory. Kill criterion:
if a ~10x larger run still shows contrast CIs centred near 0, the core
claim is dead and the line should stop.
