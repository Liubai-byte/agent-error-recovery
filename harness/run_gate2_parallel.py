#!/usr/bin/env python3
"""Gate 2 parallel resume: bounded concurrency (default 6), locked
append+fsync checkpointing, budget breaker, 429/402 stops new episodes.
Same plan/seed/prereg as run_gate2.py; resumes completed episodes.
Concurrency change authorized by user 2026-12-25; thresholds unchanged."""
import argparse, hashlib, json, os, random, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import or_client
import run_stage2 as H
from run_gate2 import (GATE_TASKS, CONFIGS, MODES, SEED, CAP_USD,
                       BREAKER_USD, USD_CNY, DECODING, RESULTS,
                       completed_keys, load_ledger)

H.ds_client = or_client
LOCK = threading.Lock()
STOP = threading.Event()
STATE = {"spent": 0.0, "episodes": 0, "ran": 0}
OUT = RESULTS / "episodes.jsonl"
LEDGER = None


def append_locked(path, rec):
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with LOCK:
        with open(path, "a") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())


def save_ledger_locked():
    with LOCK:
        LEDGER["spent_usd"] = round(STATE["spent"], 6)
        LEDGER["episodes"] = STATE["episodes"]
        H.save_json(RESULTS / "ledger.json", LEDGER)


def run_one(rec, config, specs, cases, by_id):
    if STOP.is_set():
        return "skipped-stop"
    with LOCK:
        if STATE["spent"] >= BREAKER_USD:
            STOP.set()
            return "skipped-breaker"
    ep = None
    for attempt in (1, 2):
        or_client.reset_call_log()
        try:
            ep = H.run_episode(rec, config, specs, cases, by_id, mock=False)
            ep["status"] = "completed"
            ep["attempts"] = attempt
            ep["calls_provenance"] = list(or_client.call_log())
            break
        except or_client.APIError as e:
            append_locked(OUT, {
                "instance_id": rec["instance_id"], "config": config,
                "seed": SEED, "status": "incomplete", "attempt": attempt,
                "error": f"HTTP {e.status}",
                "error_payload": str(e.payload)[:500],
                "calls_provenance": list(or_client.call_log()),
                "utc": datetime.now(timezone.utc).isoformat()})
            print(f"API error HTTP {e.status} {rec['instance_id']} {config} "
                  f"attempt {attempt}: {str(e.payload)[:200]}", flush=True)
            if e.status in (402, 429):
                STOP.set()
                with LOCK:
                    LEDGER["events"].append(
                        {"event": "stop_402_429", "status": e.status,
                         "utc": datetime.now(timezone.utc).isoformat()})
                save_ledger_locked()
                return "STOP"
            if e.status == 400:
                return "incomplete-400"
            time.sleep(5)
        except Exception as e:
            append_locked(OUT, {
                "instance_id": rec["instance_id"], "config": config,
                "seed": SEED, "status": "incomplete", "attempt": attempt,
                "error": f"{type(e).__name__}: {e}"[:300],
                "calls_provenance": list(or_client.call_log()),
                "utc": datetime.now(timezone.utc).isoformat()})
            print(f"episode exception {type(e).__name__}: {e} "
                  f"{rec['instance_id']} {config}", flush=True)
            return "incomplete-exc"
    ep["seed"] = SEED
    ep["gate"] = "gate2_qwen35_9b"
    ep["finished_utc"] = datetime.now(timezone.utc).isoformat()
    ep["episode_id"] = hashlib.sha1(
        f"{rec['instance_id']}|{config}|{SEED}|False".encode()).hexdigest()[:12]
    ep["cost_usd"] = round(ep["cost_cny_est"], 6)
    ep["cost_cny_est"] = round(ep["cost_usd"] * USD_CNY, 6)
    ep["model"] = or_client.MODEL
    ep["decoding"] = DECODING
    append_locked(OUT, ep)
    with LOCK:
        STATE["spent"] = round(STATE["spent"] + ep["cost_usd"], 6)
        STATE["episodes"] += 1
        STATE["ran"] += 1
        ran, cum = STATE["ran"], STATE["spent"]
    save_ledger_locked()
    print(f"[{ran}] {rec['instance_id']} {config} success={ep['success']} "
          f"hit={ep['fault_hit']} trig={ep['triggers']} steps={ep['steps']} "
          f"cost=${ep['cost_usd']} cum=${cum} wall={ep['wall_s']}s",
          flush=True)
    return "completed"


def main():
    global LEDGER
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    specs = H.load_specs()
    data = json.load(open(H.DATA))
    all_c2 = data["c2"]
    by_id = {r["instance_id"]: r for r in all_c2}
    units = [by_id[f"{t}_{m}"] for t in GATE_TASKS for m in MODES]
    cases = H.build_case_bank(all_c2, extra_excluded=GATE_TASKS)
    plan = [(u, c) for u in units for c in CONFIGS]
    random.Random(SEED).shuffle(plan)
    done = completed_keys(OUT)
    todo = [(u, c) for u, c in plan
            if (u["instance_id"], c, SEED) not in done]
    print(f"plan 224, completed {len(done)}, todo {len(todo)}, "
          f"workers {args.workers}", flush=True)
    LEDGER = load_ledger()
    done_cost = 0.0
    if OUT.exists():
        for line in open(OUT):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("status") == "completed":
                done_cost += r.get("cost_usd", 0) or 0
    STATE["spent"] = round(max(LEDGER["spent_usd"],
                               done_cost + LEDGER.get("smoke_usd", 0)), 6)
    STATE["episodes"] = max(LEDGER["episodes"], len(done))
    spend = or_client.key_spend()
    LEDGER["events"].append(
        {"event": "parallel_resume", "workers": args.workers,
         "completed_before": len(done), "spend": spend,
         "utc": datetime.now(timezone.utc).isoformat()})
    save_ledger_locked()
    print("key_spend_before:", json.dumps(spend), flush=True)
    print("ledger spent_usd:", STATE["spent"], flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one, u, c, specs, cases, by_id)
                for u, c in todo]
        results = [f.result() for f in as_completed(futs)]
    from collections import Counter
    print("outcomes:", dict(Counter(results)), flush=True)
    spend = or_client.key_spend()
    LEDGER["events"].append(
        {"event": "key_spend_after_parallel", "spend": spend,
         "utc": datetime.now(timezone.utc).isoformat()})
    LEDGER["parallel_wall_s"] = round(time.time() - t0, 1)
    save_ledger_locked()
    print("key_spend_after:", json.dumps(spend), flush=True)
    print(f"ran {STATE['ran']} episodes; cumulative ${STATE['spent']}; "
          f"wall {LEDGER['parallel_wall_s']}s", flush=True)


if __name__ == "__main__":
    main()
