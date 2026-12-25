# Stage 0 + Stage 1 Report (2026-12-24)

## G0 verdict: gap narrowed, not gone
No isomorphic paper exists for pre-registered directional D×R / D×V interaction
contrasts conditioned on manipulated explicit-vs-silent faults + frozen-config
transfer loss + observable-attribute selection rule. But generic claims are
taken: Jin et al. 2611.29290 (factorial interactions, visible-signal recovery),
Sentry 2610.02994 (bundled D+R+V, full playbook hurts, frozen transfer),
EDGAR 2612.05065, Bench2Robust 2608.11977, DARC 2608.11772. Claim must shrink
to the observability-conditioned interaction contrasts; if interactions do not
differ by fault observability, novelty collapses. Detail: literature/G0_audit.md.

## Repos
ToolMaze github.com/Zhudongsheng75/ToolMaze @ e44d77e; dataset Apache-2.0
(HF dongsheng/ToolMaze, downloaded c1/c2 parquet without login, 500+500 rows);
code has NO licence → clean-room harness, no repo code executed/copied.
ToolBench-X code MIT but dataset licence restrictive (academic only, no
redistribution/modification without approval). Detail: reports/repo_audit.md.

## Harness deviations from native ToolMaze (documented)
1. Tool behaviour simulated from dataset execution traces (clean = reference
   output; victim = pre-generated perturbed output; P1/P3 first call only,
   P2/P4 every call). No plugins run.
2. Victim fixed to trace's is_perturbed tool; native C2 is first-touch among
   alternatives. Consequence observed: agent often picks the alternative
   first and never hits the fault (P3 task_001: 3/4 configs, 0 hits).
   MUST fix to first-touch before Stage 2.
3. Scoring: deterministic path completion with clean outputs (native judge
   ignores arguments/output quality). No LLM judge, no judge cost.
4. Own fault-aware system prompt, same for all configs; temp 0, max 12 steps,
   max_tokens 800/call, parallel tool calls handled.

## Stage 1 smoke results (20/20 completed, deepseek-flash, off-peak)
Selection: C2_task_001 P1–P4 (paired) + C2_task_002_P3, × Base/D/D+R/D+V,
order shuffled seed 20261224. Descriptive only, n=5/config.

| config | success | avg prompt tok | avg out tok | cache-hit | avg cost ¥/ep | avg latency |
|---|---|---|---|---|---|---|
| Base | 3/5 | 7345 | 1196 | 88.2% | 0.0063 | 7.5s |
| D | 3/5 | 7728 | 1595 | 82.8% | 0.0086 | 10.6s |
| D+R | 3/5 | 6631 | 1383 | 84.2% | 0.0073 | 9.2s |
| D+V | 3/5 | 7310 | 1364 | 83.7% | 0.0074 | 9.3s |

By mode: P1 4/4, P3 8/8, P2 0/4, P4 0/4. Permanent faults all failed:
agent retries victim and does not switch to the alternative tool even with
D/R/V notes. Parse failures: 2 diagnosis JSON (fallback used). Module
triggers fired on explicit/permanent anomalies; silent P3 often avoided
entirely via alternative-first choice (see deviation 2).

Total estimated spend ¥0.148 (cap ¥3). Balance before/after both ¥27.39 —
no deduction visible yet (billing lag or rounding; estimated cost is
~0.5% of balance). Reconcile later; do not treat as free.

One incomplete record: first attempt HTTP 400 (system note injected between
parallel tool messages) — fixed by deferring notes until after all tool
messages; balance confirmed unchanged, episode rerun successfully. Record
kept in episodes.jsonl as status=incomplete.

## Cost extrapolation (measured ¥0.0074/episode avg)
- Stage 2 (120 ep): ~¥0.89 off-peak / ¥1.78 peak
- 16-config single-env (480 ep): ~¥3.56 / ¥7.12
- Formal-scale illustration (25,600 ep): ~¥190 / ¥380
Far below earlier estimates because prompt/episode is ~7k not 40k tokens
and cache-hit rate is ~85%. Caveat: C2 tasks, short paths; C3/C4 and
ToolBench-X episodes will cost more; permanent-fault episodes cost most.

## Recommendation
Proceed to Stage 2 design, but fix first: (1) first-touch victim selection
so silent faults actually hit; (2) include R-only and V-only configs (6-config
design) to estimate interactions; (3) stratify corruption types, include
silent types that don't trip null-field anomaly detection (fact_contradiction
etc.) — current trigger only catches error/missing-field anomalies;
(4) permanent-fault switching failure is itself a signal worth measuring
properly. Budget is not the constraint; construct validity is.

## Files
- literature/G0_audit.md
- reports/repo_audit.md, reports/stage0_stage1_report.md
- harness/run_smoke.py, harness/ds_client.py, harness/extract_tasks.py
- results/stage1_smoke/{episodes.jsonl,manifest.json,ledger.json,episodes_mock.jsonl}
- data/perturbed_c1_c2.json (+ parquet), repos/{ToolMaze,ToolBench-X}
