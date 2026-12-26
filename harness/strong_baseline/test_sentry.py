#!/usr/bin/env python3
"""Zero-cost offline tests for Sentry-style strong baseline. No API."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run_stage2 as rs
import sentry as sb

fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)

# --- config parsing / ablations ---
o = sb.parse_config("SENTRY")
check("SENTRY all on", all(o.values()))
check("noselective switch", not sb.parse_config("SENTRY-noselective")["selective"])
check("noplaybook switch", not sb.parse_config("SENTRY-noplaybook")["playbook"])
check("noverify switch", not sb.parse_config("SENTRY-noverify")["verify"])
try:
    sb.parse_config("SENTRY-bogus"); check("bad config rejected", False)
except ValueError:
    check("bad config rejected", True)

# --- need-check selectivity ---
need, why = sb.rule_need_check("t", {"error": "boom"}, ["error: boom"], [])
check("need: explicit error intervenes", need)
need, why = sb.rule_need_check("t", {"price": -3}, ["negative price: -3"], [])
check("need: single weak silent suppressed", not need)
need, _ = sb.rule_need_check("t", {"price": -3, "count": 9},
                             ["negative price", "count mismatch"], [])
check("need: two silent reasons intervenes", need)
hist = [{"tool": "t", "anomaly": True, "reasons": ["x"]},
        {"tool": "alt", "anomaly": False, "reasons": []}]
need, why = sb.rule_need_check("t", {"price": -3}, ["negative price"], hist)
check("need: self-recovered suppressed", not need and "self-recovered" in why)
hist2 = [{"tool": "t", "anomaly": True, "reasons": ["x"]}]
need, _ = sb.rule_need_check("t", {"price": -3}, ["negative price"], hist2)
check("need: repeat anomaly intervenes", need)

# --- playbook leakage + retrieval ---
units, all_c2, by_id = rs.load_data()
eval_tasks = {u["task_id"] for u in units}
pb = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
check("playbook seeded non-empty", len(pb) > 100)
check("seed excludes eval tasks",
      all(l["source_task_id"] not in eval_tasks for l in pb.lessons))
# even if a same-task lesson sneaks in, retrieval must exclude it
pb.add({"lesson_id": "leak_test", "source_task_id": units[0]["task_id"],
        "failure_type": "explicit_error", "labels": ["x"],
        "text": "explicit error switch alternative tool recovery",
        "origin": "verified_recovery"})
hits = pb.retrieve("explicit error switch alternative tool",
                   failure_type="explicit_error",
                   exclude_task_ids={units[0]["task_id"]})
check("retrieval excludes same-task lesson",
      all(h["lesson_id"] != "leak_test" for h in hits) and hits)
check("retrieval k<=5", len(hits) <= 5)
check("retrieval empty on nonsense",
      pb.retrieve("zzzqqq nonexistentterm") == [])
check("duplicate lesson rejected", not pb.add(
    {"lesson_id": "leak_test", "source_task_id": "other",
     "failure_type": "x", "labels": [], "text": "t", "origin": "seed"}))

# --- recovery verification (observable only) ---
v = sb.verify_recovery("t", [{"tool": "alt", "anomaly": False}])
check("verify: switch recovered", v["verdict"] == "recovered")
v = sb.verify_recovery("t", [{"tool": "t", "anomaly": False}])
check("verify: retry recovered", v["verdict"] == "recovered")
v = sb.verify_recovery("t", [{"tool": "t", "anomaly": True},
                             {"tool": "t", "anomaly": True}])
check("verify: persistent anomaly not recovered",
      v["verdict"] == "not_recovered")
v = sb.verify_recovery("t", [{"tool": "alt", "anomaly": False},
                             {"tool": "t", "anomaly": True}])
check("verify: relapse not recovered", v["verdict"] == "not_recovered")
v = sb.verify_recovery("t", [])
check("verify: no later events not recovered",
      v["verdict"] == "not_recovered")

# --- mock episodes: all configs, clean episode selectivity ---
specs = rs.load_specs()
for cfg in sb.CONFIGS:
    pb2 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
    ep = sb.run_episode_sentry(units[0], cfg, specs, pb2, by_id, mock=True)
    check(f"mock {cfg} completes with triggers",
          "SentrySoft" in ep["triggers"] and ep["fault_hit"])
    for ev in ep["module_events"]:
        if ev["module"] == "SentrySoft":
            check(f"mock {cfg} soft has recovery verification",
                  "recovery_verification" in ev)
            check(f"mock {cfg} lessons not from same task",
                  all(not lid.startswith(f"seed_{ep['task_id']}_")
                      for lid in ev["lessons"]))
# clean P0 episode: no intervention at all
p0 = by_id[units[0]["task_id"] + "_P0"]
pb3 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
ep = sb.run_episode_sentry(p0, "SENTRY", specs, pb3, by_id, mock=True)
check("clean episode: zero soft interventions",
      ep["triggers"]["SentrySoft"] == 0)
# noselective intervenes at least as often as selective (same unit)
pb4 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
ep_sel = sb.run_episode_sentry(units[0], "SENTRY", specs, pb4, by_id,
                               mock=True)
pb5 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
ep_nosel = sb.run_episode_sentry(units[0], "SENTRY-noselective", specs,
                                 pb5, by_id, mock=True)
check("noselective >= selective interventions",
      ep_nosel["triggers"]["SentrySoft"] >= ep_sel["triggers"]["SentrySoft"])
check("selective runs need checks", ep_sel["triggers"]["NeedCheck"] >= 1)
check("noselective skips need checks",
      ep_nosel["triggers"]["NeedCheck"] == 0)
# noplaybook: no lessons in notes
pb6 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
ep_np = sb.run_episode_sentry(units[0], "SENTRY-noplaybook", specs, pb6,
                              by_id, mock=True)
check("noplaybook: no lessons retrieved",
      all(ev.get("lessons", []) == [] for ev in ep_np["module_events"]
          if ev["module"] == "SentrySoft"))
# frozen vs admit: admission only adds verified lessons, size grows or not
pb7 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
n0 = len(pb7)
ep_ad = sb.run_episode_sentry(units[0], "SENTRY", specs, pb7, by_id,
                              mock=True, admit_lessons=True)
check("admit: playbook growth == admitted count",
      len(pb7) - n0 == len(ep_ad["lessons_admitted"]))
check("admitted lessons excluded for same task later",
      all(h["lesson_id"] not in ep_ad["lessons_admitted"]
          for h in pb7.retrieve("error switch alternative",
                                exclude_task_ids={units[0]["task_id"]})))
# hard repair: invalid tool name rejected, not executed
class BadToolPolicy(sb.MockSentryPolicy):
    def __init__(self, sim):
        super().__init__(sim); self.bad_done = False
    def agent_turn(self, messages, tools):
        if not self.bad_done:
            self.bad_done = True; self.calls += 1
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "bad1", "type": "function",
                "function": {"name": "nonexistent_tool_xyz",
                             "arguments": "{}"}}]}
        return super().agent_turn(messages, tools)
sim_probe = rs.Simulator(units[0], by_id)
pol = BadToolPolicy(sim_probe)
pb8 = sb.seed_playbook(all_c2, exclude_task_ids=eval_tasks)
ep_hard = sb.run_episode_sentry(units[0], "SENTRY", specs, pb8, by_id,
                                policy=pol, mock=True)
# mock retries the rejected tool name once (its anomaly reaction), so
# hard repair may fire twice; what matters: it fires and never executes
check("hard repair triggered", ep_hard["triggers"]["SentryHard"] >= 1)
check("hard repair tool not in sim log",
      all(e["tool"] != "nonexistent_tool_xyz" for e in ep_hard["tool_log"]))
# real run without policy must refuse (no accidental paid calls)
try:
    sb.run_episode_sentry(units[0], "SENTRY", specs, pb8, by_id, mock=False)
    check("real run without policy refused", False)
except ValueError:
    check("real run without policy refused", True)

print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
