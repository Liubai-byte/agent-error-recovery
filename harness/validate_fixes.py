#!/usr/bin/env python3
"""Paid validation for 2026-12-24 fixes, cap ¥2 (breaker ¥1.8 est.).
1) seed parameter probe 2) decoding repeatability (thinking top_p .95 vs
non-thinking temp 0) 3) D+V / V end-to-end episodes with new V.
Checkpointed per call/episode to results/fix_validation/."""
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import ds_client, run_stage2 as rs

OUT = rs.ROOT / "results" / "fix_validation"
OUT.mkdir(parents=True, exist_ok=True)
spent = 0.0

def record(obj):
    with open(OUT / "validation.jsonl", "a") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush(); os.fsync(f.fileno())

def guard():
    if ds_client.is_peak():
        raise SystemExit("peak hours: pause paid validation")
    if spent >= 1.8:
        raise SystemExit(f"budget breaker at est ¥{spent:.3f}")

bal_before = ds_client.balance()
record({"event": "balance_before", "balance": bal_before,
        "utc": datetime.now(timezone.utc).isoformat()})
print("balance_before", bal_before)

# 1) seed probe
guard()
try:
    r = ds_client.chat([{"role": "user", "content": "Reply with exactly: ok"}],
                       max_tokens=64, thinking={"type": "disabled"},
                       reasoning_effort="none", temperature=0, seed=42)
    spent += r["cost_cny"]
    record({"event": "seed_probe", "accepted": True,
            "content": r["response"]["choices"][0]["message"].get("content"),
            "cost_cny": r["cost_cny"]})
    print("seed accepted")
except ds_client.APIError as e:
    record({"event": "seed_probe", "accepted": False, "status": e.status,
            "payload": str(e.payload)[:300]})
    print("seed rejected HTTP", e.status, str(e.payload)[:200])
    if e.status in (402, 429):
        raise SystemExit("stop 402/429")

# 2) repeatability: same prompt x3 each regime
prompt = [{"role": "user", "content":
           "Pick a random integer between 1 and 1000000. Reply with only the number."}]
for label, kw in [("thinking_top_p_0.95",
                   dict(thinking={"type": "enabled"},
                        reasoning_effort="high", top_p=0.95)),
                  ("nonthinking_temp_0",
                   dict(thinking={"type": "disabled"},
                        reasoning_effort="none", temperature=0))]:
    outs = []
    for i in range(3):
        guard()
        r = ds_client.chat(prompt, max_tokens=512, **kw)
        spent += r["cost_cny"]
        c = r["response"]["choices"][0]["message"].get("content")
        outs.append(c)
        record({"event": "repeatability", "regime": label, "rep": i,
                "content": c, "cost_cny": r["cost_cny"],
                "finish_reason": r["finish_reason"]})
    print(label, outs)

# 3) end-to-end V / D+V episodes (2 units x 2 configs)
specs = rs.load_specs(); units, all_c2, by_id = rs.load_data()
cases = rs.build_case_bank(all_c2)
picked = [u for u in units if u["perturbation_mode"] in ("P4", "P3")][:2]
for rec in picked:
    for cfg in ("V", "D+V"):
        guard()
        ep = rs.run_episode(rec, cfg, specs, cases, by_id, mock=False, rep=0)
        ep["status"] = "completed"
        spent += ep["cost_cny_est"]
        record({"event": "episode", **ep})
        vev = [e for e in ep["module_events"] if e["module"] == "V"]
        print(rec["instance_id"], cfg, "success", ep["success"],
              "strict", ep["score_detail"]["strict_arg_success"],
              "V", [(e["verdict"], e["probe_tool"]) for e in vev],
              "cost", ep["cost_cny_est"])

bal_after = ds_client.balance()
record({"event": "balance_after", "balance": bal_after,
        "spent_cny_est": round(spent, 6),
        "utc": datetime.now(timezone.utc).isoformat()})
print("balance_after", bal_after, "spent est ¥", round(spent, 4))
