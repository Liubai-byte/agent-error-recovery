# Harness Bug Audit — 2026-12-24

Scope: `harness/run_stage2.py`, `harness/ds_client.py`,
`harness/analyze_stage2.py`, Stage 2 records (240 episodes). User request:
fix the diagnosis-parse bug (format control allowed), then look for other
bugs. No Stage 3 / large run. Validation spend cap ¥1.

## 1. Diagnosis parse bug — FIXED

Root cause: `diagnose()` asked for free-form JSON with `max_tokens=300`
while thinking mode was on by default, so reasoning consumed the output
budget; 60/135 Stage-2 diagnoses were unparsed (19 empty content, 41
truncated/invalid JSON), and the fallback injected the raw truncated text
as `suggested_action`, contaminating D / D+R / D+V.

Fix (`run_stage2.py: parse_diagnosis_text, DIAG_SYSTEM, FlashPolicy.diagnose`;
`ds_client.chat` gained documented `response_format` / `thinking` /
`reasoning_effort` parameters — DeepSeek API docs, checked 2026-12-24):
- `response_format={"type":"json_object"}` (JSON output mode) + strict
  format instruction with example shape and length caps in the prompt.
- `thinking={"type":"disabled"}` for the diagnosis call so reasoning
  cannot eat the budget.
- `max_tokens` 300 → 1024.
- Validation: fault_type str ≤80 chars, confidence a real number in
  [0,1] (bool rejected), suggested_action str ≤240 chars.
- One repair retry on parse failure; final failure injects a clean
  generic note, never raw text. `parse_status`/`parse_attempts` logged;
  interface (fault_type/confidence/suggested_action/raw) unchanged.

Validation (`harness/validate_diagnosis_fix.py`,
`results/diagnosis_fix_validation.jsonl`): 30 real Stage-2 anomalous
outputs replayed (P1×8/P2×8/P3×7/P4×7; 24 of them previously unparsed).
**Parse success 30/30 (100%), all on first attempt**, vs historical
75/135 (55.6%). Cost est. ¥0.0157 total (cap ¥1; balance ¥25.11 before
and after — billing lag). Reasoning tokens 0, finish_reason stop 30/30,
mean latency 1.28 s. Confidence: explicit mean 0.84 (n=16), silent 0.83
(n=14) — the Stage-2 "silent overconfidence" (0.93 vs 0.91) was partly
an artefact of which diagnoses happened to parse; do not carry it forward
without re-measurement.

Comparability: D-containing configs are NOT directly comparable to
Stage 2 (diagnosis quality/format changed by design). That is the point
of the fix; Stage 2 D estimates should be treated as contaminated.

## 2. Other issues, ranked by severity

### Critical / high (design-level, not silently redesigned)

1. **temperature=0 is not deterministic on deepseek-flash.** Per DeepSeek
   API docs (checked 2026-12-24): thinking mode clamps temperature
   <0.95 to 0.95; non-thinking fixes it at 1.0 and ignores the passed
   value. Stage 2 ran thinking-on (default), so sampling was ~0.95
   despite `temperature: 0` in every record. Seed only shuffled episode
   order; no API seed is sent. Impact: run-to-run variance is real,
   "paired" cells are single samples, replication will differ.
   Recommendation: decide and document the decoding regime explicitly
   (e.g. thinking on + reasoning_effort low, accept stochasticity and
   budget replicates), and stop recording temperature as if it pinned
   decoding. Documented in `ds_client.chat` docstring. Not changed
   silently because it changes the agent regime.

2. **Agent `max_tokens=800` truncated thinking: 44/240 episodes ended
   with an empty final answer** (empty assistant turn, reasoning_content
   median ~3.4k chars ≈ the 800-token cap; finish_reason was not
   recorded, so this is inferred, not proven per-episode). All 44 scored
   failure. This is a harness artefact mixed into every config
   (Base 8, D 6, R 5, V 7, D+R 9, D+V 9 empty finals).
   FIXED: `MAX_TOKENS` 800 → 4096; `finish_reasons` and
   `truncated_calls` now recorded per episode. Comparability break:
   success rates will rise for all configs; Stage 2 numbers are a lower
   bound under a tighter cap.

3. **V adds almost no independent evidence.** `verify()` is only called
   when `anomaly()` already fired, and its evidence starts as the
   trigger reasons — so verdict was "inconsistent" in 84/84 Stage-2 V
   events, and cross-output checks added evidence in only 13/84. V as
   implemented ≈ restating the trigger + advice, sharing the detector
   with the trigger. The D×V interaction therefore does not test
   "independent-evidence correction" as pre-registered. Needs a real
   independent channel (e.g. re-query via alternative tool, schema/
   invariant checks not used for triggering) before a 10× run, or the
   claim must be relabelled.

4. **Anomaly detector is tuned to the 10 pilot tasks.** On Stage-2
   records: sensitivity 243/243 perturbed outputs, clean false
   positives 24/1312 (1.8%, all "missing/empty field" on legitimately
   null clean fields). But over all C2 data, silent perturbed outputs
   are detected only ~70% (P3 139/198, P4 135/188 unique outputs;
   explicit 380/380). A 10× run over all 100 C2 tasks will have ~30%
   of silent faults never trigger any module — trigger coverage must be
   reported per stratum and the detector improved on held-out tasks
   (not the evaluation tasks) or coverage treated as part of the
   estimand. "Missing/empty" is the sole reason for 59 unique silent
   perturbed outputs, so it cannot simply be removed despite the FPs.

5. **Scoring ignores arguments and answer correctness.**
   `Simulator.call` ignores `args` (350/1555 Stage-2 calls had args
   differing from reference, all served the stored output), and
   `score()` = some valid path's tools each called cleanly at least
   once + non-empty final answer. Wrong-argument calls, wrong order,
   and wrong final answers can still succeed. Acceptable for a pilot
   signal, not for a paper endpoint; add argument checks and an
   answer-content check (deterministic where possible) before formal
   runs.

### Medium

6. **Parallel tool calls confound first-touch/switching.** 398 assistant
   turns issued parallel calls; in 83, both candidate tools were called
   in the same turn — the second is clean by construction and
   `switched_after_fault` counts it as a switch although no recovery
   decision occurred. Report switch rate excluding same-turn parallels,
   or serialize candidate calls.

7. **R retrieval is weak and partly templated.** No leakage (case bank
   excludes selected + smoke tasks; verified, 352 cases). But retrieved
   cases matched the episode's exact mode only 56/148, same explicit/
   silent kind 98/148, same victim tool 59/148; 18/92 R events retrieved
   nothing (and injected an empty "[Retrieved past cases]" note —
   FIXED: no note when no hits). Case text is a template with the
   ground-truth-derived recovery action. R harm in Stage 2 may be
   implementation weakness, not retrieval per se. Needs real case
   content + better matching before interpreting D×R.

8. **Tool-call argument parse failures conflated with diagnosis
   failures.** `parse_failures` total 77 = 60 diagnosis + 17 invalid
   tool-argument JSON (Base had 5). Now split: `diag_parse_attempt_
   failures` added; `parse_failures` still counts final diagnosis
   failures + argument failures for backward compatibility — use the
   new fields in future analysis.

9. **Retry/uncertain-failure accounting.** A transient APIError retry
   re-runs the whole episode; the failed attempt's cost is not in the
   ledger. Non-API exceptions (timeout/network) previously crashed the
   run with nothing saved. FIXED: generic exceptions are recorded as
   incomplete and the episode is not blind-retried (outcome may have
   been billed). APIError whole-episode retry cost gap remains —
   documented; Stage 2 had attempts=1 for all 240, so no impact there.

10. **Resume/ledger correctness.** Manifest and `balance_before` were
    overwritten on resume; a crash between episode append and ledger
    save would undercount spend. FIXED: manifest/`balance_before`
    preserved on resume; ledger spend/episodes reconciled from durable
    `episodes.jsonl` at startup. Duplicate episode keys: none in
    Stage 2 (240 unique cells); `analyze_stage2.py` now asserts on
    duplicate cells and warns on missing cells instead of silently
    overwriting.

11. **Cost estimate bias.** Ledger est. ¥2.347 vs balance delta ¥2.01
    at run end (¥25.24), and balance later fell to ¥25.11 (billing
    lag) — estimate is ~10% high, likely USD_CNY=7.3 / CNY pricing.
    Usage accounting itself is consistent (hit+miss=prompt for all
    episodes; reasoning tokens are a subset of completion and correctly
    not double-charged). Peak multiplier uses response-time clock.
    Fine for budget breakers (conservative), not for exact reporting.

### Low / checked OK

12. Marker substring false positives (`internal` ⊂ `international`):
    FIXED to token matching; detector sensitivity on Stage-2 records
    stays 243/243, clean FP unchanged 24/1312 (regression-tested).
13. Model pinning: every call path goes through `ds_client.chat` with
    hard-coded `deepseek-flash`; no other model reachable. Returned
    model/finish_reason now recorded.
14. Trigger cap (2/module/episode) saturated in D 21, R 14, V 13
    episodes — later anomalies get no module; document in design.
15. `load_specs` glob order could overwrite duplicate tool names;
    `perturbed_out` keeps first perturbed output per tool across paths.
    No impact observed in Stage 2; note for scale-up.
16. Order randomization: single shuffle seed, configs interleaved;
    fault-hit 209/240 (31 episodes never touched a candidate, all
    failed) — inherent to first-touch design, report as stratum.

## 3. Tests

`harness/test_harness.py` (zero cost): diagnosis parser accept/reject/
caps, marker token matching, detector regression on Stage-2 records
(243/243), case-bank leakage, mock episodes for all 6 configs.
All pass. `analyze_stage2.py` re-run OK (240 completed, no dup/missing).

## 4. Ready for a 10× run?

Not yet as-is. Must decide/fix first: (a) decoding regime — temperature
does not pin sampling (issue 1); (b) V independent-evidence channel or
relabel claim (3); (c) detector coverage on held-out silent faults (4);
(d) scoring with argument/answer checks (5). Diagnosis format (the
asked bug) and agent truncation (2) are fixed; both break direct
comparability with Stage 2 D-config and overall success numbers, which
is unavoidable and should be stated in any write-up.

## 5. Update 2026-12-24 (three design fixes implemented)
- Issue 1 decoding: FIXED as honest regime (agent thinking on, top_p
  0.95 floor, temperature omitted; diagnosis non-thinking temp 0).
  Correction: clamped parameter is top_p, not temperature; temperature
  is ignored in thinking mode. Seed accepted by API, effect unverified,
  deliberately not sent for reps. Reps=3 in Stage 3 design.
- Issue 3 V: FIXED. verify_independent() probes alternative tool;
  mock: silent inconsistent 94/100, clean false-inconsistent 0/100.
  Probe excluded from path credit.
- Issue 4 detector: v2 generic rules; silent detection 509/600=84.8%
  (C1 86%, C2 84.3%), clean FP ~1.6%, explicit 100%. Caveat: rules
  informed by miss inspection; coverage reported live in Stage 3.
- Issue 5 scoring: partial. strict_arg_success secondary endpoint;
  Stage-2 rescore Base 22->4, D 25->7, R 18->4, V 26->9, D+R 22->5,
  D+V 18->5. Answer key-value check feasible (119/131).
- Validation spend ~¥0.026 (cap ¥2): results/fix_validation/.
- New pre-registered design: reports/stage3_design.md (awaiting approval).
