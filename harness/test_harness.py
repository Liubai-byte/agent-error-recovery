#!/usr/bin/env python3
"""Zero-cost unit/mock tests for harness fixes (2026-12-24 bug audit)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import run_stage2 as rs

fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)

# --- diagnosis parser ---
p, e = rs.parse_diagnosis_text('{"fault_type":"silent_corruption","confidence":0.8,"suggested_action":"switch tool"}')
check("parse ok", p and p["confidence"] == 0.8 and e is None)
p, e = rs.parse_diagnosis_text('```json\n{"fault_type":"x","confidence":1,"suggested_action":"y"}\n```')
check("parse fenced", p is not None)
for bad in ["", "   ", '{"fault_type":"x","confidence":0.9,"suggested_act',
            '{"fault_type":"x","confidence":1.5,"suggested_action":"y"}',
            '{"fault_type":"x","confidence":true,"suggested_action":"y"}',
            '{"confidence":0.5,"suggested_action":"y"}', "not json"]:
    p, e = rs.parse_diagnosis_text(bad)
    check(f"parse rejects {bad[:30]!r}", p is None and e)
p, _ = rs.parse_diagnosis_text(json.dumps(
    {"fault_type": "a" * 200, "confidence": 0.5, "suggested_action": "b" * 500}))
check("parse caps lengths", len(p["fault_type"]) == 80 and len(p["suggested_action"]) == 240)

# --- anomaly marker token matching (was substring: 'internal' in 'international') ---
check("no FP international", not rs.anomaly({"city": "international airport"})[0])
check("marker token hit", rs.anomaly({"order_id": "UNKNOWN"})[0])
check("marker internal_error hit", rs.anomaly({"status": "internal_error"})[0])

# --- detector regression on Stage 2 records: sensitivity must stay 243/243 ---
eps_path = rs.ROOT / "results/stage2/episodes.jsonl"
if eps_path.exists():
    tp = fn = fp = tn = 0
    for line in open(eps_path):
        e = json.loads(line)
        for t in e.get("tool_log", []):
            bad, _ = rs.anomaly(t["output"])
            if t["perturbed"]:
                tp += bad; fn += not bad
            else:
                fp += bad; tn += not bad
    check(f"detector sensitivity {tp}/{tp+fn}", fn == 0)
    print(f"     clean FP {fp}/{fp+tn}")

# --- mock episodes all configs ---
specs = rs.load_specs(); units, all_c2, by_id = rs.load_data()
cases = rs.build_case_bank(all_c2)
check("case bank no leakage", all(
    c["case_id"].rsplit("_", 1)[0] not in rs.BASE_TASKS
    and c["case_id"].rsplit("_", 1)[0] not in ("C2_task_001", "C2_task_002")
    for c in cases))
for cfg in rs.CONFIGS:
    ep = rs.run_episode(units[0], cfg, specs, cases, by_id, mock=True)
    check(f"mock {cfg} completes", ep["fault_hit"] and "finish_reasons" in ep)
    for ev in ep["module_events"]:
        if ev["module"] == "D":
            check(f"mock {cfg} diag parse_status", ev["diagnosis"]["parse_status"] == "ok")

# --- detector v2 generic rules ---
check("detector end<=start", rs.anomaly({"start_time": "15:00", "end_time": "14:00"})[0])
check("detector arithmetic", rs.anomaly({"unit_price": 10, "quantity": 3, "amount": 0})[0])
check("detector clean arithmetic ok", not rs.anomaly({"unit_price": 10, "quantity": 3, "amount": 30})[0])
check("detector invalid date", rs.anomaly({"query_date": "2025-13-40"})[0])
check("detector brightness range", rs.anomaly({"brightness": -150})[0])

# --- V independent probe: verdict from alt tool, no path credit ---
units2, all_c2b, by_idb = rs.load_data()
rec = [u for u in units2 if u["perturbation_mode"] == "P4"][0]
sim = rs.Simulator(rec, by_idb)
suspect = sim.candidates[0]; sim.victim = suspect
vres = rs.verify_independent(sim, suspect, sim.perturbed_out[suspect])
check("V probe tool is alternative", vres["probe_tool"] != suspect)
check("V probe not in agent log", len(sim.log) == 0 and len(sim.probe_log) == 1)
check("V evidence cites probe tool", vres["probe_tool"] in vres["evidence"])
clean_v = rs.verify_independent(sim, suspect, sim.clean[suspect])
check("V clean not inconsistent", clean_v["verdict"] != "inconsistent")
check("V probe victim refused", sim.probe(suspect).get("error") is not None)

# --- decoding honesty ---
check("agent decoding no fake temp", rs.AGENT_DECODING["temperature_requested"] is None
      and rs.AGENT_DECODING["top_p_effective"] == 0.95)
ep = rs.run_episode(units2[0], "D+V", specs, cases, by_idb, mock=True, rep=2)
check("episode rep+decoding recorded", ep["rep"] == 2 and "decoding" in ep
      and "accepted" in ep["decoding"]["api_seed_supported"])
check("strict arg score present", "strict_arg_success" in ep["score_detail"])

print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)

# --- appended checks run via separate invocation guard below ---
