# Idea: output-token budget as a hidden confound in Agent benchmarks

Recorded 2026-12-24 at the user's request, to raise when talking with
Xingshan Zeng （曾幸山）. Origin: user's observation during Stage 2 / manipulation
gate that raising agent max_tokens 800 → 4096 coincided with Base success
rising (~55% Stage 2 → ~73% gate interim), i.e. success bought with
compute/memory budget.

## Observation (not yet causal)
- Stage 2: agent max_tokens=800, thinking mode; 44/240 episodes ended with
  empty final answer (truncated thinking), counted as failures.
- After raising cap to 4096 (plus other fixes, different tasks), Base success
  rose and Oracle headroom shrank. Confounded: task set, detector/V/diagnosis
  fixes, stochastic decoding. Causality not established.

## Why "more compute = stronger" alone is not novel
Test-time scaling is well studied; Jin et al. arXiv:2611.29290 factorial
includes inference budget axis; HAL / AI Agents That Matter argue cost must
be reported with success.

## Potentially novel angles
1. Truncation as hidden confound: Agent benchmark papers often don't report
   max_tokens or truncation rate; cross-paper success comparisons may partly
   compare output budgets. Evaluation-methodology angle.
2. Compute-matched recovery: D/V modules spend extra model calls. Same token
   budget spent on diagnosis/verification vs simply letting Base think longer
   — which wins? A null result ("just think longer") is publishable.
3. Success-vs-budget curve shape by fault observability: explicit faults may
   be information-limited (budget doesn't help), silent faults may be
   compute-limited (budget helps detect). Connects to conditional-interference
   claim.

## Cheap test to establish causality
Same tasks/config, sweep max_tokens ∈ {256, 512, 800, 2048, 4096, 8192},
measure success, truncation rate (finish_reason=length, empty answers),
tokens/cost/latency, split explicit vs silent. A few hundred episodes, a few
CNY on DeepSeek Flash. Then compute-matched arm: Base+extra budget vs D/V at
equal total tokens.

## Status
Idea only. No novelty audit or sweep run yet. User chose to record it for the
Zeng conversation rather than pursue immediately (2026-12-24).
