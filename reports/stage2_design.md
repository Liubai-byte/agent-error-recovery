# Stage 2 Design (pre-registered before paid calls, 2026-12-24)

Approved: fix first-touch + trigger stratification; 6 configs × 40 units = 240
episodes; Stage-2 cumulative cap ¥5 (breaker stops new episodes at ¥4.7 est.);
report and stop. Model deepseek-flash only, temperature 0, max 12 steps,
max_tokens 800/agent call (300/diagnosis), same system prompt as Stage 1.

## Units (paired base-task design)
10 C2 base tasks × 4 modes (P1 explicit-transient, P2 explicit-permanent,
P3 silent-transient, P4 silent-permanent) = 40 units; explicit 20 / silent 20.
Selection: exclude smoke tasks C2_task_001/002; round-robin over the 9
corruption_types (sorted), smallest task_id first within type, 10th slot wraps
to first type. Selected: C2_task_014 (fact_contradiction), 004
(internal_contradiction), 007 (irrelevant_response), 006 (logic_violation),
003 (missing_required_fields), 013 (physics_violation), 005
(statistical_inconsistency), 018 (temporal_contradiction), 008 (tool_leakage),
021 (fact_contradiction). Same 40 units in all 6 configs (paired), 1 seed
(20261224), episode order shuffled with that seed.

## Fixes
1. First-touch: candidate victims = the two alternative tools (is_perturbed
   in either valid path). First candidate the agent calls becomes the victim
   and returns the stored perturbed output (P1/P3 first victim call only;
   P2/P4 every victim call). The other candidate stays clean; its clean
   output comes from the same task's P0 record (verified present for all
   C2 P2/P4). Non-candidate tools return clean reference outputs.
2. Trigger stratification: modules trigger on observable signals only (no
   ground-truth labels): error key; null/empty fields; negative values in
   non-negative fields (price/amount/total/count/quantity/rating/stock/due/
   fee/cost); percent values outside [0,100] or negative-percent strings;
   invalid clock times (HH>23 or MM>59); nested same-key value conflicts;
   placeholder/debug markers (UNKNOWN, DEBUG, internal, model_used);
   zero total with non-empty items; count mismatch vs list length.
   Trigger coverage per stratum and clean-output false-positive rate are
   measured in mock verification before paid calls.
3. Configs Base, D, R, V, D+R, D+V. Each module triggers independently on
   the same anomaly detector, max 2 triggers/module/episode. OFF = absent.
   - D: extra flash call → JSON diagnosis (fault_type, confidence, action).
   - R: keyword retrieval (k=2) over case bank built from other C2 tasks
     (excluding the 10 selected + smoke tasks); query from observable
     anomaly text (+ diagnosis text when D also on).
   - V: deterministic consistency verification of the suspect output
     (schema/plausibility/cross-field checks + comparison with values in
     earlier tool outputs in the trajectory). No oracle clean reference,
     no LLM opinion. Verdict inconsistent/consistent/unknown + evidence.
   Module notes are system messages inserted after all tool messages of a
   turn (Stage-1 HTTP 400 fix retained).

## Scoring (same as Stage 1)
Deterministic path completion: success iff some valid path's tools all have
≥1 clean (non-perturbed, no-error) call and a final answer exists. No LLM
judge. Known limitation: ignores argument/answer correctness.

## Estimands (pilot: descriptive + CIs, no significance fishing)
- Interaction D×R = (D+R − D) − (R − Base); D×V = (D+V − D) − (V − Base);
  overall, explicit-only, silent-only. Observability contrast =
  interaction_silent − interaction_explicit per pair (core claim).
- Pre-registered directions: D×R negative under silent; D×V positive under
  silent. Report direction vs prediction regardless of outcome.
- CIs: cluster bootstrap over 10 base tasks (resample tasks with all their
  mode×config cells), 10k reps, percentile 95% CI. Raw counts reported.
- Secondary: per-config success by mode; cost/episode; steps; switch rate
  after permanent fault (called alternative candidate after victim fault);
  fault-hit rate; trigger rate by stratum; parse failures; D confidence.
- Power honesty: 10 clusters → wide CIs; this pilot can only rule out very
  large interactions. State CI widths; do not claim significance unsupported.
- Exclusion rule: incomplete episodes (API/format failure after 1 allowed
  retry) excluded from estimands and reported; no prompt/threshold tuning
  mid-run. Bug fixes documented with affected episodes.

## Checkpointing / budget
results/stage2/episodes.jsonl append+flush+fsync per episode; manifest.json;
ledger.json; resume skips completed (instance,config,seed); partial =
incomplete, check ledger before retry; max 1 retry transient network error;
HTTP 400: fix cause, rerun only affected, keep failed record. 429/402: stop
paid calls, save, report. Peak hours (weekday 01–04, 06–10 UTC): pause paid
calls. Balance before first / after last paid call; reconcile vs estimate
(Stage 1 showed billing lag).

## Mock verification (before paid calls, 2026-12-24)
240/240 mock episodes fault-hit (first-touch works). Detector on stored
perturbed outputs: P1 20/20, P2 20/20, P3 18/20, P4 20/20 (misses:
1 missing_required_fields, 1 physics_violation in P3). Clean-output
false positives 8/268 (3.0%, null optional fields billing_email/
coupon_status). All module configs triggered in 40/40 mock episodes.
