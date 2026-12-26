# Strong baseline (Sentry-style)

Clean-room Sentry-style system for the Agent error-recovery project.
Design + fidelity/simplification table: `reports/strong_baseline_design.md`.
No paid calls from this package; a real run needs an injected policy.

## Offline test (free)
```bash
cd ~/workspace/agent_error_recovery
.venv/bin/python harness/strong_baseline/test_sentry.py
```

## Use
```python
import sys; sys.path.insert(0, "harness"); sys.path.insert(0, "harness/strong_baseline")
import run_stage2 as rs, sentry as sb
specs = rs.load_specs(); units, all_c2, by_id = rs.load_data()
eval_tasks = {u["task_id"] for u in units}
playbook = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
ep = sb.run_episode_sentry(units[0], "SENTRY", specs, playbook, by_id, mock=True)
```
Configs: `SENTRY`, `SENTRY-noselective`, `SENTRY-noplaybook`,
`SENTRY-noverify`, `SENTRY-nodiagnosis`.

## Later paid run with Qwen3.5-9B (not yet approved)
Inject a policy exposing `agent_turn` + `diagnose` (reuse gate2's
OpenRouter-backed policy; model `qwen/qwen3.5-9b`, provider pinned,
see `harness/or_client.py`). Optional hooks: `need_check` (LLM gate;
default is the rule gate), lesson distillation (default template).
Estimated extra cost: ~1 diagnosis call per soft intervention
(~$0.0002–0.0004), interventions capped at 3/episode and reduced by
the need check; calibrate with a smoke run first.
Preregister before spending: frozen vs online-admit playbook, episode
order (online protocol), need-check version/thresholds, seeding
exclusions, contrasts + multiplicity correction, budget cap.
Parallel runs must freeze or shard the playbook — shared mutable
playbook state across parallel episodes is not reproducible.
