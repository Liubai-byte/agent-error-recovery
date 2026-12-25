#!/usr/bin/env python3
"""Manipulation-check gate: 8 fresh C2 tasks x P1-P4 x 7 configs
(Base/D/R/V/D+R/D+V/Oracle) x 1 rep = 224 episodes. Design:
reports/manipulation_gate_design.md. Cap ¥3, breaker ¥2.7 est.
Flash only, off-peak only, per-episode checkpoint+fsync, resume."""
import argparse, hashlib, json, random, sys, time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ds_client
import run_stage2 as H

ROOT = H.ROOT
RESULTS = ROOT / "results" / "manipulation_gate"
GATE_TASKS = ["C2_task_034", "C2_task_016", "C2_task_036", "C2_task_028",
              "C2_task_012", "C2_task_015", "C2_task_010", "C2_task_020"]
CONFIGS = ["Base", "D", "R", "V", "D+R", "D+V", "Oracle"]
MODES = ["P1", "P2", "P3", "P4"]
SEED = 20261226
BUDGET_CAP_CNY = 3.0
STOP_NEW_AT_CNY = 2.7


def completed_keys(out_path):
    keys = set()
    if out_path.exists():
        for line in open(out_path):
            try:
                r = json.loads(line)
                if r.get("status") == "completed" and not r.get("mock"):
                    keys.add((r["instance_id"], r["config"], r["seed"]))
            except Exception:
                pass
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--max-episodes", type=int, default=224)
    args = ap.parse_args()

    specs = H.load_specs()
    data = json.load(open(H.DATA))
    all_c2 = data["c2"]
    by_id = {r["instance_id"]: r for r in all_c2}
    units = [by_id[f"{t}_{m}"] for t in GATE_TASKS for m in MODES]
    cases = H.build_case_bank(all_c2, extra_excluded=GATE_TASKS)
    assert not any(c["case_id"].rsplit("_", 1)[0] in GATE_TASKS for c in cases), \
        "case bank leakage: gate task in bank"
    plan = [(u, c) for u in units for c in CONFIGS]
    random.Random(SEED).shuffle(plan)
    plan = plan[:args.max_episodes]

    RESULTS.mkdir(parents=True, exist_ok=True)
    manifest = {"seed": SEED, "gate_tasks": GATE_TASKS, "modes": MODES,
                "configs": CONFIGS, "units": [u["instance_id"] for u in units],
                "selection_rule": "8 fresh C2 tasks, round-robin sorted "
                "corruption_type smallest task_id, excl Stage2 10 + smoke "
                "001/002; x P1-P4; order shuffled seed 20261226",
                "planned": [{"instance_id": u["instance_id"], "config": c}
                            for u, c in plan],
                "budget_cap_cny": BUDGET_CAP_CNY,
                "stop_new_at_cny": STOP_NEW_AT_CNY, "mock": args.mock,
                "created_utc": datetime.now(timezone.utc).isoformat()}
    mpath = RESULTS / ("manifest_mock.json" if args.mock else "manifest.json")
    if args.mock or not mpath.exists():
        H.save_json(mpath, manifest)
    ledger = H.load_json(RESULTS / "ledger.json",
                         {"spent_cny_est": 0.0, "episodes": 0, "events": []})
    out_path = RESULTS / ("episodes_mock.jsonl" if args.mock else "episodes.jsonl")
    if not args.mock:
        done_cost, done_n = 0.0, 0
        if out_path.exists():
            for line in open(out_path):
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("status") == "completed" and not r.get("mock"):
                    done_cost += r.get("cost_cny_est", 0) or 0
                    done_n += 1
        if done_n:
            ledger["spent_cny_est"] = round(
                max(ledger["spent_cny_est"], done_cost), 6)
            ledger["episodes"] = max(ledger["episodes"], done_n)
        bal = ds_client.balance()
        ledger.setdefault("balance_before", bal)
        ledger["events"].append({"event": "balance_before", "balance": bal,
                                 "utc": datetime.now(timezone.utc).isoformat()})
        H.save_json(RESULTS / "ledger.json", ledger)
        print("balance_before:", json.dumps(bal, ensure_ascii=False), flush=True)

    done = completed_keys(out_path) if not args.mock else set()
    if args.mock and out_path.exists():
        out_path.unlink()
    ran = 0
    t_start = time.time()
    for rec, config in plan:
        # run_episode stamps H.SEED; override after return. Resume key
        # uses gate SEED, stored on the record below.
        if (rec["instance_id"], config, SEED) in done:
            continue
        if not args.mock:
            if ds_client.is_peak():
                print("PEAK hours: pausing paid calls", flush=True)
                ledger["events"].append(
                    {"event": "peak_pause",
                     "utc": datetime.now(timezone.utc).isoformat()})
                H.save_json(RESULTS / "ledger.json", ledger)
                break
            if ledger["spent_cny_est"] >= STOP_NEW_AT_CNY:
                print("budget breaker at", ledger["spent_cny_est"], flush=True)
                break
        ep = None
        for attempt in (1, 2):
            try:
                ep = H.run_episode(rec, config, specs, cases, by_id,
                                   mock=args.mock)
                ep["status"] = "completed"
                ep["attempts"] = attempt
                break
            except ds_client.APIError as e:
                H.append_line(out_path, {
                    "instance_id": rec["instance_id"], "config": config,
                    "seed": SEED, "mock": args.mock, "status": "incomplete",
                    "attempt": attempt, "error": f"HTTP {e.status}",
                    "error_payload": str(e.payload)[:500],
                    "utc": datetime.now(timezone.utc).isoformat()})
                ledger["events"].append(
                    {"event": "api_error", "status": e.status,
                     "instance_id": rec["instance_id"], "config": config,
                     "attempt": attempt})
                if not args.mock:
                    H.save_json(RESULTS / "ledger.json", ledger)
                print(f"API error HTTP {e.status} {rec['instance_id']} "
                      f"{config} attempt {attempt}", flush=True)
                if e.status in (402, 429):
                    ep = "STOP"
                    break
                if e.status == 400:
                    ep = None
                    break
                time.sleep(5)
            except Exception as e:
                H.append_line(out_path, {
                    "instance_id": rec["instance_id"], "config": config,
                    "seed": SEED, "mock": args.mock, "status": "incomplete",
                    "attempt": attempt,
                    "error": f"{type(e).__name__}: {e}"[:300],
                    "utc": datetime.now(timezone.utc).isoformat()})
                ledger["events"].append(
                    {"event": "episode_exception",
                     "instance_id": rec["instance_id"], "config": config,
                     "attempt": attempt})
                if not args.mock:
                    H.save_json(RESULTS / "ledger.json", ledger)
                print(f"episode exception {type(e).__name__} "
                      f"{rec['instance_id']} {config}", flush=True)
                ep = None
                break
        if ep == "STOP":
            print("STOP paid calls (402/429)", flush=True)
            break
        if ep is None:
            continue
        ep["seed"] = SEED
        ep["gate"] = "manipulation_check"
        ep["finished_utc"] = datetime.now(timezone.utc).isoformat()
        ep["episode_id"] = hashlib.sha1(
            f"{rec['instance_id']}|{config}|{SEED}|{args.mock}".encode()
        ).hexdigest()[:12]
        H.append_line(out_path, ep)
        if not args.mock:
            ledger["spent_cny_est"] = round(
                ledger["spent_cny_est"] + ep["cost_cny_est"], 6)
            ledger["episodes"] += 1
            H.save_json(RESULTS / "ledger.json", ledger)
        ran += 1
        print(f"[{ran}] {rec['instance_id']} {config} success={ep['success']} "
              f"hit={ep['fault_hit']} trig={ep['triggers']} "
              f"cost=¥{ep['cost_cny_est']} cum=¥{ledger['spent_cny_est']} "
              f"wall={ep['wall_s']}s", flush=True)

    if not args.mock:
        bal = ds_client.balance()
        ledger["balance_after"] = bal
        ledger["events"].append({"event": "balance_after", "balance": bal,
                                 "utc": datetime.now(timezone.utc).isoformat()})
        ledger["run_wall_s"] = round(time.time() - t_start, 1)
        H.save_json(RESULTS / "ledger.json", ledger)
        print("balance_after:", json.dumps(bal, ensure_ascii=False), flush=True)
    print(f"ran {ran} episodes; cumulative est ¥{ledger['spent_cny_est']}",
          flush=True)


if __name__ == "__main__":
    main()
