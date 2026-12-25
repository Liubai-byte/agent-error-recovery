# Agent Error Recovery — Stage 0 + Stage 1

Plan: `~/workspace/your_files/agent_error_recovery_research_plan_v0.2.md`
Approved 2026-12-24: Stage 0 (zero-cost) + Stage 1 smoke (ToolMaze, 5 units × 4 configs
Base/D/D+R/D+V = 20 episodes), cumulative API cap ¥3, then report and stop.
Model: `deepseek-flash` only, temperature 0.

## Status
- [x] G0 literature audit → `literature/G0_audit.md`
- [x] Repo/data/licence audit → `reports/repo_audit.md`, clones in `repos/`
- [x] Harness (D/R/V modules, checkpointing, budget breaker) → `harness/`
- [x] Mock-policy smoke (zero cost)
- [x] Stage 1 paid smoke (only if G0 gap survives + mock passes, off-peak only)
- [x] Final report

## Layout
- `literature/` G0 audit
- `repos/` ToolMaze / ToolBench-X clones (read-only reference)
- `harness/` our runner (calls DeepSeek via connector surrogate; no keys in files/env)
- `results/stage1_smoke/` episodes.jsonl, manifest.json, ledger.json, trajectories/
- `reports/` repo audit + final report

## Update 2026-12-24 (Stage 2 + bug audit)
- [x] Stage 2: 6 configs × 40 units = 240/240, est. ¥2.35 (cap ¥5) → `reports/stage2_report.md`
- [x] Diagnosis-parse bug fixed (JSON mode + thinking off + validation/retry):
      validation 30/30 parse success, est. ¥0.016 → `results/diagnosis_fix_validation.jsonl`
- [x] Harness bug audit → `reports/bug_audit.md`; tests → `harness/test_harness.py`
- Not ready for 10× run until: decoding regime (temperature not pinned on
  deepseek-flash), V independent-evidence channel, detector coverage on
  held-out silent faults, argument/answer-aware scoring.

## Update 2026-12-24 (design fixes + Stage 3 design)
- [x] Decoding honesty: agent thinking on + top_p 0.95 floor, temperature
      omitted (ignored in thinking mode); diagnosis non-thinking temp 0.
      Seed accepted by API, not sent for reps.
- [x] V independent probe via alternative tool (mock: silent inconsistent
      94/100, clean false-inconsistent 0/100; probe excluded from scoring)
- [x] Detector v2 generic rules: silent 509/600=84.8%, clean FP ~1.6%
      (`harness/eval_detector.py`)
- [x] Strict-arg secondary scoring; Stage-2 offline rescore in design doc
- [x] Validation spend ~¥0.026 → `results/fix_validation/validation.jsonl`
- [ ] Stage 3 run (7,200 eps, cap ¥90, 25% checkpoint) — awaiting approval
      → `reports/stage3_design.md`

## Update 2026-12-24 (manipulation-check gate)
- [x] Gate: 8 fresh C2 tasks x P1-P4 x 7 configs (incl. Oracle) = 224/224,
      est. ¥2.51 (cap ¥3), balance ¥25.07 -> ¥22.92.
      Verdict FAIL: Oracle-Base +0.0pp overall (+12.5pp permanent);
      D/V alone flat; instrumentation clean (diag parse 0/96, silent
      detector coverage 87.6%). Base already switches 93% after permanent
      faults; failures dominated by downstream step omission on 2/8 tasks.
      Do NOT run Stage 3 as designed; redesign endpoint/task selection and
      re-demonstrate oracle headroom first.
      -> `reports/manipulation_gate_report.md`,
      design `reports/manipulation_gate_design.md`,
      raw `results/manipulation_gate/`.
