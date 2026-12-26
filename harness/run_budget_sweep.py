#!/usr/bin/env python3
"""Output-budget sweep: Base only, max_tokens in {256,512,800,2048,4096,8192},
same 8 C2 tasks x P1-P4 as gate2, qwen/qwen3.5-9b pinned DeepInfra bf16.
Prereg: reports/budget_sweep_prereg.md (cap $0.4, breaker $0.36,
combined daily guardrail stop at $0.95). Concurrency <=4 (gate2 parallel).
Per-episode locked append+fsync, resume, 429/402 stop."""
import hashlib, json, os, random, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import or_client
import run_stage2 as H
from run_gate2 import GATE_TASKS, MODES, USD_CNY

H.ds_client = or_client
ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results" / "budget_sweep"
OUT = RESULTS / "episodes.jsonl"
BUDGETS = [256, 512, 800, 2048, 4096, 8192]
SEED = 20261228
CAP_USD, BREAKER_USD, DAILY_STOP = 0.4, 0.36, 0.95
LOCK = threading.Lock()
STOP = threading.Event()
STATE = {"spent": 0.0, "episodes": 0, "ran": 0}
LEDGER = {"cap_usd": CAP_USD, "breaker_usd": BREAKER_USD,
          "spent_usd": 0.0, "episodes": 0, "events": []}
_tls = threading.local()

# Vary agent max_tokens per thread without touching harness globals:
_orig_agent_turn = H.FlashPolicy.agent_turn
def agent_turn_budget(self, messages, tools):
    return self._chat(messages, tools=tools,
                      max_tokens=getattr(_tls, "max_tokens", 4096))
H.FlashPolicy.agent_turn = agent_turn_budget


def append_locked(rec):
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with LOCK:
        with open(OUT, "a") as f:
            f.write(line); f.flush(); os.fsync(f.fileno())


def save_ledger():
    with LOCK:
        LEDGER["spent_usd"] = round(STATE["spent"], 6)
        LEDGER["episodes"] = STATE["episodes"]
        H.save_json(RESULTS / "ledger.json", LEDGER)


def combined_daily_spend():
    """key-info usage_total = today's spend against $1 guardrail."""
    try:
        return or_client.key_spend().get("usage_total") or 0.0
    except Exception:
        return None


def run_one(rec, budget, specs, cases, by_id):
    if STOP.is_set():
        return "skipped-stop"
    with LOCK:
        if STATE["spent"] >= BREAKER_USD:
            STOP.set(); return "skipped-breaker"
    _tls.max_tokens = budget
    ep = None
    for attempt in (1, 2):
        or_client.reset_call_log()
        try:
            ep = H.run_episode(rec, "Base", specs, cases, by_id, mock=False)
            ep["status"] = "completed"; ep["attempts"] = attempt
            ep["calls_provenance"] = list(or_client.call_log())
            break
        except or_client.APIError as e:
            append_locked({"instance_id": rec["instance_id"], "config": "Base",
                           "max_tokens": budget, "seed": SEED,
                           "status": "incomplete", "attempt": attempt,
                           "error": f"HTTP {e.status}",
                           "error_payload": str(e.payload)[:500],
                           "calls_provenance": list(or_client.call_log()),
                           "utc": datetime.now(timezone.utc).isoformat()})
            print(f"API error HTTP {e.status} {rec['instance_id']} "
                  f"budget={budget} attempt {attempt}", flush=True)
            if e.status in (402, 429):
                STOP.set()
                with LOCK:
                    LEDGER["events"].append(
                        {"event": "stop_402_429", "status": e.status,
                         "utc": datetime.now(timezone.utc).isoformat()})
                save_ledger(); return "STOP"
            if e.status == 400:
                return "incomplete-400"
            time.sleep(5)
        except Exception as e:
            append_locked({"instance_id": rec["instance_id"], "config": "Base",
                           "max_tokens": budget, "seed": SEED,
                           "status": "incomplete", "attempt": attempt,
                           "error": f"{type(e).__name__}: {e}"[:300],
                           "calls_provenance": list(or_client.call_log()),
                           "utc": datetime.now(timezone.utc).isoformat()})
            print(f"exception {type(e).__name__}: {e} "
                  f"{rec['instance_id']} budget={budget}", flush=True)
            return "incomplete-exc"
    ep["seed"] = SEED
    ep["experiment"] = "budget_sweep"
    ep["max_tokens"] = budget
    ep["finished_utc"] = datetime.now(timezone.utc).isoformat()
    ep["episode_id"] = hashlib.sha1(
        f"{rec['instance_id']}|Base|{budget}|{SEED}".encode()).hexdigest()[:12]
    ep["cost_usd"] = round(ep["cost_cny_est"], 6)
    ep["cost_cny_est"] = round(ep["cost_usd"] * USD_CNY, 6)
    ep["model"] = or_client.MODEL
    ep["decoding"] = {"agent": {"reasoning": "enabled", "temperature": 0.7,
                                "top_p": 0.95, "max_tokens": budget},
                      "provider": or_client.PROVIDER}
    ep["empty_final_answer"] = not (ep.get("final_answer") or "").strip()
    append_locked(ep)
    with LOCK:
        STATE["spent"] = round(STATE["spent"] + ep["cost_usd"], 6)
        STATE["episodes"] += 1; STATE["ran"] += 1
        ran, cum = STATE["ran"], STATE["spent"]
    save_ledger()
    print(f"[{ran}] {rec['instance_id']} budget={budget} "
          f"success={ep['success']} trunc_calls={ep['truncated_calls']} "
          f"out_tok={ep['usage'].get('completion')} "
          f"cost=${ep['cost_usd']} cum=${cum}", flush=True)
    return "completed"


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    specs = H.load_specs()
    data = json.load(open(H.DATA))
    all_c2 = data["c2"]
    by_id = {r["instance_id"]: r for r in all_c2}
    units = [by_id[f"{t}_{m}"] for t in GATE_TASKS for m in MODES]
    cases = H.build_case_bank(all_c2, extra_excluded=GATE_TASKS)
    plan = [(u, b) for u in units for b in BUDGETS]
    random.Random(SEED).shuffle(plan)
    done = set()
    if OUT.exists():
        for line in open(OUT):
            try: r = json.loads(line)
            except Exception: continue
            if r.get("status") == "completed":
                done.add((r["instance_id"], r["max_tokens"]))
                STATE["spent"] = round(STATE["spent"] + (r.get("cost_usd") or 0), 6)
                STATE["episodes"] += 1
    todo = [(u, b) for u, b in plan if (u["instance_id"], b) not in done]
    manifest = {"seed": SEED, "gate_tasks": GATE_TASKS, "modes": MODES,
                "config": "Base", "budgets": BUDGETS, "model": or_client.MODEL,
                "provider": or_client.PROVIDER, "cap_usd": CAP_USD,
                "breaker_usd": BREAKER_USD, "daily_stop_usd": DAILY_STOP,
                "prereg": "reports/budget_sweep_prereg.md",
                "plan": [[u["instance_id"], b] for u, b in plan]}
    if not (RESULTS / "manifest.json").exists():
        H.save_json(RESULTS / "manifest.json", manifest)
    spend = or_client.key_spend()
    LEDGER["events"].append({"event": "key_spend_before", "spend": spend,
                             "utc": datetime.now(timezone.utc).isoformat()})
    save_ledger()
    print(f"plan 192, completed {len(done)}, todo {len(todo)}, "
          f"spent_so_far ${STATE['spent']}", flush=True)
    print("key_spend_before:", json.dumps(spend), flush=True)
    if (spend.get("usage_total") or 0) >= DAILY_STOP:
        print("daily guardrail near limit; not starting", flush=True)
        return
    t0 = time.time()
    # daily-spend watchdog: check every 30s, stop new episodes at $0.95
    def watchdog():
        while not STOP.is_set():
            time.sleep(30)
            s = combined_daily_spend()
            if s is not None and s >= DAILY_STOP:
                print(f"watchdog: daily spend ${s} >= {DAILY_STOP}, stopping",
                      flush=True)
                STOP.set()
                with LOCK:
                    LEDGER["events"].append(
                        {"event": "stop_daily_guardrail", "spend": s,
                         "utc": datetime.now(timezone.utc).isoformat()})
                save_ledger()
                return
    threading.Thread(target=watchdog, daemon=True).start()
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(run_one, u, b, specs, cases, by_id)
                for u, b in todo]
        results = [f.result() for f in as_completed(futs)]
    STOP.set()
    from collections import Counter
    print("outcomes:", dict(Counter(results)), flush=True)
    spend = or_client.key_spend()
    LEDGER["events"].append({"event": "key_spend_after", "spend": spend,
                             "utc": datetime.now(timezone.utc).isoformat()})
    LEDGER["wall_s"] = round(time.time() - t0, 1)
    save_ledger()
    print("key_spend_after:", json.dumps(spend), flush=True)
    print(f"ran {STATE['ran']} episodes; cumulative ${STATE['spent']}; "
          f"wall {LEDGER['wall_s']}s", flush=True)


if __name__ == "__main__":
    main()
