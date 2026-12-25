#!/usr/bin/env python3
"""Replay fixed diagnose() on 30 real Stage-2 anomalous outputs.
Cap: stop starting new calls at ¥0.9 estimated (task cap ¥1). Flash only,
off-peak only. Results append+fsync per call; resume skips done sample_ids."""
import hashlib, json, os, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import ds_client, run_stage2 as rs

ROOT = rs.ROOT
OUT = ROOT / "results" / "diagnosis_fix_validation.jsonl"
LEDGER = ROOT / "results" / "diagnosis_fix_ledger.json"
STOP_AT = 0.9

def sample_inputs(n=30):
    eps = [json.loads(l) for l in open(ROOT / "results/stage2/episodes.jsonl")]
    cands = []
    for e in eps:
        query = next((m["content"] for m in e["messages"]
                      if m.get("role") == "user"), "")
        for ev in e["module_events"]:
            if ev["module"] != "D":
                continue
            out = next((t["output"] for t in e["tool_log"]
                        if t["tool"] == ev["tool"] and t["perturbed"]), None)
            if out is None:
                out = next((t["output"] for t in e["tool_log"]
                            if t["tool"] == ev["tool"]
                            and rs.anomaly(t["output"])[0]), None)
            if out is None:
                continue
            sid = hashlib.sha1(json.dumps(
                [e["instance_id"], e["config"], ev["tool"], out],
                sort_keys=True, default=str).encode()).hexdigest()[:12]
            cands.append({"sample_id": sid, "instance_id": e["instance_id"],
                          "mode": e["mode"], "fault_kind": e["fault_kind"],
                          "config": e["config"], "tool": ev["tool"],
                          "query": query, "output": out,
                          "was_unparsed": ev["diagnosis"]["fault_type"] == "unparsed"})
    # dedupe, then stratified deterministic pick: unparsed first within
    # explicit/silent, round-robin modes P1..P4
    seen, uniq = set(), []
    for c in cands:
        if c["sample_id"] not in seen:
            seen.add(c["sample_id"]); uniq.append(c)
    picked = []
    for mode in ("P1", "P2", "P3", "P4"):
        pool = sorted([c for c in uniq if c["mode"] == mode],
                      key=lambda c: (not c["was_unparsed"], c["sample_id"]))
        picked.append(pool)
    out = []
    while len(out) < n and any(picked):
        for pool in picked:
            if pool and len(out) < n:
                out.append(pool.pop(0))
    return out

def main():
    if ds_client.is_peak():
        print("PEAK hours: not running paid validation"); return
    samples = sample_inputs(30)
    print("samples", len(samples), Counter(s["mode"] for s in samples),
          "was_unparsed", sum(s["was_unparsed"] for s in samples))
    done = set()
    spent = 0.0
    if OUT.exists():
        for line in open(OUT):
            r = json.loads(line); done.add(r["sample_id"])
            spent += r.get("cost_cny_est", 0) or 0
    bal_before = ds_client.balance()
    print("balance_before", json.dumps(bal_before, ensure_ascii=False))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for s in samples:
        if s["sample_id"] in done:
            continue
        if spent >= STOP_AT:
            print("budget breaker", spent); break
        if ds_client.is_peak():
            print("PEAK: pause"); break
        pol = rs.FlashPolicy()
        try:
            diag = pol.diagnose(s["query"], s["tool"], s["output"])
        except ds_client.APIError as e:
            rec = {**{k: s[k] for k in ("sample_id", "instance_id", "mode",
                   "fault_kind", "config", "tool", "was_unparsed")},
                   "status": "api_error", "http": e.status,
                   "cost_cny_est": round(pol.cost, 6),
                   "utc": datetime.now(timezone.utc).isoformat()}
            with open(OUT, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush(); os.fsync(f.fileno())
            print("API error", e.status)
            if e.status in (402, 429):
                break
            continue
        spent += pol.cost
        rec = {**{k: s[k] for k in ("sample_id", "instance_id", "mode",
               "fault_kind", "config", "tool", "was_unparsed")},
               "status": "completed", "diagnosis": diag,
               "parse_ok": diag["parse_status"] == "ok",
               "api_calls": pol.calls,
               "finish_reasons": dict(pol.finish_reasons),
               "usage": dict(pol.usage),
               "cost_cny_est": round(pol.cost, 6),
               "latency_s": round(pol.latency, 2),
               "utc": datetime.now(timezone.utc).isoformat()}
        with open(OUT, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush(); os.fsync(f.fileno())
        print(s["sample_id"], s["mode"], "was_unparsed" if s["was_unparsed"] else "",
              "parse_ok", rec["parse_ok"], "attempts", diag["parse_attempts"],
              "conf", diag["confidence"], f"¥{pol.cost:.4f} cum ¥{spent:.4f}")
    bal_after = ds_client.balance()
    ledger = {"spent_cny_est": round(spent, 6), "cap_cny": 1.0,
              "balance_before": bal_before, "balance_after": bal_after,
              "utc": datetime.now(timezone.utc).isoformat()}
    with open(LEDGER, "w") as f:
        json.dump(ledger, f, indent=2, ensure_ascii=False)
        f.flush(); os.fsync(f.fileno())
    print("balance_after", json.dumps(bal_after, ensure_ascii=False))
    print(f"total est ¥{spent:.4f}")

if __name__ == "__main__":
    main()
