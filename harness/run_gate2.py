#!/usr/bin/env python3
"""Gate 2: Qwen3.5-9B via OpenRouter, same 8 tasks x P1-P4 x 7 configs
= 224 eps as Flash manipulation gate. Prereg:
reports/gate2_qwen35_9b_prereg.md. Cap $0.5, breaker $0.45.
Per-episode checkpoint+fsync, resume, USD ledger incl. smoke spend."""
import argparse, hashlib, json, random, sys, time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import or_client
import run_stage2 as H

H.ds_client = or_client  # FlashPolicy now talks to OpenRouter; ds path intact
ROOT = H.ROOT
RESULTS = ROOT / "results" / "gate2_qwen35_9b"
GATE_TASKS = ["C2_task_034", "C2_task_016", "C2_task_036", "C2_task_028",
              "C2_task_012", "C2_task_015", "C2_task_010", "C2_task_020"]
CONFIGS = ["Base", "D", "R", "V", "D+R", "D+V", "Oracle"]
MODES = ["P1", "P2", "P3", "P4"]
SEED = 20261227
CAP_USD = 0.5
BREAKER_USD = 0.45
USD_CNY = 7.3
DECODING = {"agent": {"reasoning": "enabled", "temperature": 0.7,
                      "top_p": 0.95, "max_tokens": 4096, "seed": None},
            "diagnosis": {"reasoning": "disabled", "temperature": 0,
                          "response_format": "json_object",
                          "max_tokens": 1024},
            "provider_pinning": or_client.PROVIDER,
            "note": "prereg reports/gate2_qwen35_9b_prereg.md"}


def completed_keys(out_path):
    keys = set()
    if out_path.exists():
        for line in open(out_path):
            try:
                r = json.loads(line)
                if r.get("status") == "completed":
                    keys.add((r["instance_id"], r["config"], r["seed"]))
            except Exception:
                pass
    return keys


def load_ledger():
    return H.load_json(RESULTS / "ledger.json",
                       {"spent_usd": 0.0, "episodes": 0, "smoke_usd": 0.0,
                        "events": []})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--max-episodes", type=int, default=224)
    args = ap.parse_args()

    specs = H.load_specs()
    data = json.load(open(H.DATA))
    all_c2 = data["c2"]
    by_id = {r["instance_id"]: r for r in all_c2}
    units = [by_id[f"{t}_{m}"] for t in GATE_TASKS for m in MODES]
    cases = H.build_case_bank(all_c2, extra_excluded=GATE_TASKS)
    assert not any(c["case_id"].rsplit("_", 1)[0] in GATE_TASKS for c in cases)
    if args.smoke:
        plan = [(units[0], "Base"), (units[0], "D"),
                (units[5], "Oracle"), (units[10], "V")]
    else:
        plan = [(u, c) for u in units for c in CONFIGS]
        random.Random(SEED).shuffle(plan)
        plan = plan[:args.max_episodes]

    RESULTS.mkdir(parents=True, exist_ok=True)
    if not args.smoke:
        manifest = {"seed": SEED, "gate_tasks": GATE_TASKS, "modes": MODES,
                    "configs": CONFIGS,
                    "units": [u["instance_id"] for u in units],
                    "model": or_client.MODEL, "provider": or_client.PROVIDER,
                    "decoding": DECODING, "cap_usd": CAP_USD,
                    "breaker_usd": BREAKER_USD,
                    "planned": [{"instance_id": u["instance_id"], "config": c}
                                for u, c in plan],
                    "created_utc": datetime.now(timezone.utc).isoformat()}
        if not (RESULTS / "manifest.json").exists():
            H.save_json(RESULTS / "manifest.json", manifest)
    ledger = load_ledger()
    # reconcile ledger from episodes file (resume safety)
    out_path = RESULTS / ("smoke.jsonl" if args.smoke else "episodes.jsonl")
    if not args.smoke and out_path.exists():
        done_cost = done_n = 0
        for line in open(out_path):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("status") == "completed":
                done_cost += r.get("cost_usd", 0) or 0
                done_n += 1
        ledger["spent_usd"] = round(max(ledger["spent_usd"],
                                        done_cost + ledger.get("smoke_usd", 0)), 6)
        ledger["episodes"] = max(ledger["episodes"], done_n)
    spend = or_client.key_spend()
    ledger["events"].append({"event": "key_spend_before_smoke" if args.smoke
                             else "key_spend_before", "spend": spend,
                             "utc": datetime.now(timezone.utc).isoformat()})
    H.save_json(RESULTS / "ledger.json", ledger)
    print("key_spend_before:", json.dumps(spend), flush=True)
    print("ledger spent_usd:", ledger["spent_usd"], flush=True)

    done = completed_keys(out_path) if not args.smoke else set()
    ran = 0
    t_start = time.time()
    for rec, config in plan:
        if (rec["instance_id"], config, SEED) in done:
            continue
        if ledger["spent_usd"] >= BREAKER_USD:
            print("budget breaker at $", ledger["spent_usd"], flush=True)
            break
        ep = None
        for attempt in (1, 2):
            n0 = len(or_client.CALL_LOG)
            try:
                ep = H.run_episode(rec, config, specs, cases, by_id, mock=False)
                ep["status"] = "completed"
                ep["attempts"] = attempt
                ep["calls_provenance"] = or_client.CALL_LOG[n0:]
                break
            except or_client.APIError as e:
                H.append_line(out_path, {
                    "instance_id": rec["instance_id"], "config": config,
                    "seed": SEED, "status": "incomplete", "attempt": attempt,
                    "error": f"HTTP {e.status}",
                    "error_payload": str(e.payload)[:500],
                    "calls_provenance": or_client.CALL_LOG[n0:],
                    "utc": datetime.now(timezone.utc).isoformat()})
                ledger["events"].append(
                    {"event": "api_error", "status": e.status,
                     "instance_id": rec["instance_id"], "config": config,
                     "attempt": attempt})
                H.save_json(RESULTS / "ledger.json", ledger)
                print(f"API error HTTP {e.status} {rec['instance_id']} "
                      f"{config} attempt {attempt}: {str(e.payload)[:300]}",
                      flush=True)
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
                    "seed": SEED, "status": "incomplete", "attempt": attempt,
                    "error": f"{type(e).__name__}: {e}"[:300],
                    "calls_provenance": or_client.CALL_LOG[n0:],
                    "utc": datetime.now(timezone.utc).isoformat()})
                print(f"episode exception {type(e).__name__}: {e} "
                      f"{rec['instance_id']} {config}", flush=True)
                ep = None
                break
        if ep == "STOP":
            print("STOP paid calls (402/429)", flush=True)
            break
        if ep is None:
            continue
        ep["seed"] = SEED
        ep["gate"] = "gate2_qwen35_9b_smoke" if args.smoke else "gate2_qwen35_9b"
        ep["finished_utc"] = datetime.now(timezone.utc).isoformat()
        ep["episode_id"] = hashlib.sha1(
            f"{rec['instance_id']}|{config}|{SEED}|{args.smoke}".encode()
        ).hexdigest()[:12]
        ep["cost_usd"] = round(ep["cost_cny_est"], 6)  # adapter USD value
        ep["cost_cny_est"] = round(ep["cost_usd"] * USD_CNY, 6)
        ep["model"] = or_client.MODEL
        ep["decoding"] = DECODING
        H.append_line(out_path, ep)
        ledger["spent_usd"] = round(ledger["spent_usd"] + ep["cost_usd"], 6)
        if args.smoke:
            ledger["smoke_usd"] = round(ledger.get("smoke_usd", 0)
                                        + ep["cost_usd"], 6)
        else:
            ledger["episodes"] += 1
        H.save_json(RESULTS / "ledger.json", ledger)
        ran += 1
        prov = {c.get("provider_returned") for c in ep["calls_provenance"]}
        print(f"[{ran}] {rec['instance_id']} {config} success={ep['success']} "
              f"hit={ep['fault_hit']} trig={ep['triggers']} "
              f"steps={ep['steps']} calls={ep['api_calls']} "
              f"cost=${ep['cost_usd']} cum=${ledger['spent_usd']} "
              f"provider={prov} wall={ep['wall_s']}s", flush=True)

    spend = or_client.key_spend()
    ledger["events"].append({"event": "key_spend_after_smoke" if args.smoke
                             else "key_spend_after", "spend": spend,
                             "utc": datetime.now(timezone.utc).isoformat()})
    ledger["run_wall_s"] = round(time.time() - t_start, 1)
    H.save_json(RESULTS / "ledger.json", ledger)
    print("key_spend_after:", json.dumps(spend), flush=True)
    print(f"ran {ran} episodes; cumulative ${ledger['spent_usd']}", flush=True)


if __name__ == "__main__":
    main()
