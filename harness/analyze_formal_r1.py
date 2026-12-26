#!/usr/bin/env python3
"""Formal r1 analysis per reports/formal_r1_prereg.md. Paired diffs,
task-cluster bootstrap CIs."""
import json, random, statistics
from collections import defaultdict
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
eps = [json.loads(l) for l in open(ROOT/"results/formal_r1/episodes.jsonl")]
eps = [e for e in eps if e.get("status") == "completed"]
print("completed", len(eps), "cost $", round(sum(e["cost_usd"] for e in eps), 4))
# unit -> config -> success
U = defaultdict(dict); task_of = {}
for e in eps:
    U[e["instance_id"]][e["config"]] = float(e["success"])
    task_of[e["instance_id"]] = e["task_id"]
meta = {e["instance_id"]: e for e in eps}
CONFIGS = ["Base","D","R","V","D+R","D+V","SENTRY","Oracle"]
for c in CONFIGS:
    v = [u[c] for u in U.values() if c in u]
    print(c, len(v), f"{statistics.mean(v):.3f}" if v else "-")
for layer, modes in [("explicit",("P1","P2")),("silent",("P3","P4")),
                     ("C2",None),("C3",None)]:
    ids = [i for i in U if (meta[i]["mode"] in modes if modes
           else meta[i]["task_id"].startswith(layer))]
    print(layer, {c: round(statistics.mean([U[i][c] for i in ids if c in U[i]]),3)
                  for c in CONFIGS if any(c in U[i] for i in ids)})

def contrast(ids, fn):
    vals = [fn(U[i]) for i in ids if fn(U[i]) is not None]
    return statistics.mean(vals) if vals else None

def boot(ids, fn, B=2000, seed=7):
    tasks = defaultdict(list)
    for i in ids: tasks[task_of[i]].append(i)
    tl = list(tasks); rng = random.Random(seed); out = []
    for _ in range(B):
        sample = [i for t in (rng.choice(tl) for _ in tl) for i in tasks[t]]
        v = contrast(sample, fn)
        if v is not None: out.append(v)
    out.sort()
    return out[int(.025*len(out))], out[int(.975*len(out))]

def diff(a, b):
    return lambda u: u[a]-u[b] if a in u and b in u else None
def inter(x):
    return lambda u: ((u["D+"+x]-u["D"])-(u[x]-u["Base"])
                      if all(k in u for k in ("D+"+x,"D",x,"Base")) else None)
sil = [i for i in U if meta[i]["mode"] in ("P3","P4")]
exp = [i for i in U if meta[i]["mode"] in ("P1","P2")]
allids = list(U)
# T4 as difference of layer means, bootstrap over tasks in both layers
def t4(ids):
    s = [i for i in ids if meta[i]["mode"] in ("P3","P4")]
    e = [i for i in ids if meta[i]["mode"] in ("P1","P2")]
    a, b = contrast(s, diff("V","Base")), contrast(e, diff("V","Base"))
    return None if a is None or b is None else a-b
for name, ids, fn in [
    ("T4 (V-Base silent minus explicit)", allids, t4),
    ("V-Base silent", sil, diff("V","Base")),
    ("V-Base explicit", exp, diff("V","Base")),
    ("D+V - SENTRY", allids, diff("D+V","SENTRY")),
    ("H1 D x R silent", sil, inter("R")),
    ("H1 D x R explicit", exp, inter("R")),
    ("H2 D x V silent", sil, inter("V")),
    ("H2 D x V explicit", exp, inter("V")),
    ("SENTRY-Base", allids, diff("SENTRY","Base")),
    ("Oracle-Base", allids, diff("Oracle","Base")),
    ("R-Base", allids, diff("R","Base")),
    ("D+R - D", allids, diff("D+R","D"))]:
    pt = fn(ids) if name.startswith("T4") else contrast(ids, fn)
    lo, hi = boot(ids, (lambda u: None) if False else fn) if not name.startswith("T4") else (None, None)
    if name.startswith("T4"):
        # cluster bootstrap manually
        tasks = defaultdict(list)
        for i in ids: tasks[task_of[i]].append(i)
        tl = list(tasks); rng = random.Random(7); out = []
        for _ in range(2000):
            sample = [i for t in (rng.choice(tl) for _ in tl) for i in tasks[t]]
            v = t4(sample)
            if v is not None: out.append(v)
        out.sort(); lo, hi = (out[int(.025*len(out))], out[min(len(out)-1,int(.975*len(out)))]) if out else (float('nan'),float('nan'))
    print(f"{name}: {pt*100:+.1f}pp 95%CI [{lo*100:+.1f},{hi*100:+.1f}]")
# headroom-normalized secondary
hr = [i for i in U if "Oracle" in U[i] and "Base" in U[i] and U[i]["Oracle"] > U[i]["Base"]]
print("headroom units", len(hr), {c: round(statistics.mean(
    [(U[i][c]-U[i]["Base"])/(U[i]["Oracle"]-U[i]["Base"]) for i in hr if c in U[i]]),3)
    for c in CONFIGS[1:-1]})
# instruments
print("truncated calls", sum(e.get("truncated_calls",0) for e in eps),
      "api calls", sum(e.get("api_calls",0) for e in eps),
      "diag parse failures", sum(e.get("parse_failures",0) for e in eps))
