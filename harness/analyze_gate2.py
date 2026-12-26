#!/usr/bin/env python3
"""Gate 2 analysis: success by config/stratum, paired diffs vs Base with
cluster bootstrap over 8 tasks, instruments, Flash-gate comparison."""
import json, random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EPS = ROOT / "results/gate2_qwen35_9b/episodes.jsonl"
FLASH = ROOT / "results/manipulation_gate/episodes.jsonl"
CONFIGS = ["Base", "D", "R", "V", "D+R", "D+V", "Oracle"]


def load(p):
    out = []
    for line in open(p):
        r = json.loads(line)
        if r.get("status") == "completed":
            out.append(r)
    return out


def rate(eps):
    return (sum(e["success"] for e in eps), len(eps))


def boot_diff(eps, cfg, base="Base", filt=None, n=10000, seed=7):
    """Paired per-unit diff cfg-base, cluster bootstrap over task_id."""
    by = {}
    for e in eps:
        if filt and not filt(e):
            continue
        by.setdefault(e["instance_id"], {})[e["config"]] = e
    units = [u for u in by.values() if cfg in u and base in u]
    if not units:
        return None
    diffs_by_task = defaultdict(list)
    for u in units:
        d = int(u[cfg]["success"]) - int(u[base]["success"])
        diffs_by_task[u[cfg]["task_id"]].append(d)
    tasks = list(diffs_by_task)
    point = sum(sum(v) for v in diffs_by_task.values()) / len(units) * 100
    rng = random.Random(seed)
    boots = []
    for _ in range(n):
        ds = []
        for _ in tasks:
            ds += diffs_by_task[rng.choice(tasks)]
        boots.append(sum(ds) / len(ds) * 100)
    boots.sort()
    return point, boots[int(0.025 * n)], boots[int(0.975 * n)], len(units)


def main():
    eps = load(EPS)
    print(f"completed episodes: {len(eps)}")
    strata = [("overall", lambda e: True),
              ("explicit", lambda e: e["fault_kind"] == "explicit"),
              ("silent", lambda e: e["fault_kind"] == "silent"),
              ("transient", lambda e: e["duration"] == "transient"),
              ("permanent", lambda e: e["duration"] == "permanent")]
    for name, f in strata:
        row = []
        for c in CONFIGS:
            s, n = rate([e for e in eps if e["config"] == c and f(e)])
            row.append(f"{c} {s}/{n}={s/n*100:.0f}%" if n else f"{c} -")
        print(f"{name:10s} " + " | ".join(row))
    print("\nPaired diffs vs Base (pp, cluster-bootstrap 95% CI over 8 tasks):")
    for c in CONFIGS[1:]:
        for name, f in [("overall", None),
                        ("permanent", lambda e: e["duration"] == "permanent"),
                        ("silent", lambda e: e["fault_kind"] == "silent")]:
            r = boot_diff(eps, c, filt=f)
            if r:
                print(f"  {c}-Base {name:10s} {r[0]:+.1f}pp [{r[1]:+.1f},{r[2]:+.1f}] n={r[3]}")
    print("\nExploratory interactions (descriptive only):")
    for a, b in [("D+R", "D"), ("D+V", "D"), ("D+V", "V")]:
        r = boot_diff(eps, a, base=b)
        if r:
            print(f"  {a}-{b} overall {r[0]:+.1f}pp [{r[1]:+.1f},{r[2]:+.1f}]")
    # instruments
    print("\nInstruments:")
    for kind in ("explicit", "silent"):
        diag = [ev for e in eps if e["fault_kind"] == kind
                for ev in e["module_events"] if ev["module"] == "D"]
        fails = sum(1 for ev in diag
                    if ev["diagnosis"]["parse_status"] != "ok")
        print(f"  diagnosis parse failure {kind}: {fails}/{len(diag)}"
              + (f" = {fails/len(diag)*100:.1f}%" if diag else ""))
    for kind in ("explicit", "silent"):
        hits = [e for e in eps if e["fault_kind"] == kind and e["fault_hit"]
                and e["config"] in ("D", "R", "V", "D+R", "D+V")]
        cov = [e for e in hits if sum(e["triggers"][m] for m in "DRV") > 0]
        print(f"  detector coverage {kind} (module configs, fault hit): "
              f"{len(cov)}/{len(hits)}"
              + (f" = {len(cov)/len(hits)*100:.1f}%" if hits else ""))
    v_ev = [ev for e in eps for ev in e["module_events"] if ev["module"] == "V"]
    from collections import Counter
    print("  V verdicts:", dict(Counter(ev["verdict"] for ev in v_ev)),
          f"unknown {sum(1 for ev in v_ev if ev['verdict']=='unknown')}/{len(v_ev)}")
    r_ev = [ev for e in eps for ev in e["module_events"] if ev["module"] == "R"]
    print(f"  R events: {len(r_ev)}")
    for c in CONFIGS:
        ce = [e for e in eps if e["config"] == c]
        hit = [e for e in ce if e["fault_hit"]]
        perm_hit = [e for e in hit if e["duration"] == "permanent"]
        sw = sum(1 for e in perm_hit if e["switched_after_fault"])
        print(f"  {c}: fault_hit {len(hit)}/{len(ce)}, permanent-hit "
              f"switch {sw}/{len(perm_hit)}"
              + (f" = {sw/len(perm_hit)*100:.0f}%" if perm_hit else ""))
    trunc = sum(e["truncated_calls"] for e in eps)
    calls = sum(e["api_calls"] for e in eps)
    print(f"  truncated calls {trunc}/{calls}; total cost "
          f"${sum(e['cost_usd'] for e in eps):.4f}; mean wall "
          f"{sum(e['wall_s'] for e in eps)/len(eps):.1f}s/ep")
    prov = Counter()
    for e in eps:
        for c in e.get("calls_provenance", []):
            prov[(c.get("model_returned"), c.get("provider_returned"))] += 1
    print("  call provenance:", dict(prov))
    print("\nPer-task success (all configs, 28 eps/task):")
    for t in sorted({e["task_id"] for e in eps}):
        te = [e for e in eps if e["task_id"] == t]
        s, n = rate(te)
        b = rate([e for e in te if e["config"] == "Base"])
        o = rate([e for e in te if e["config"] == "Oracle"])
        print(f"  {t}: {s}/{n} Base {b[0]}/{b[1]} Oracle {o[0]}/{o[1]}")
    if FLASH.exists():
        feps = load(FLASH)
        print("\nFlash gate comparison (overall):")
        for c in CONFIGS:
            s, n = rate([e for e in feps if e["config"] == c])
            s2, n2 = rate([e for e in eps if e["config"] == c])
            print(f"  {c}: Flash {s}/{n}={s/n*100:.0f}%  Qwen9B {s2}/{n2}={s2/n2*100:.0f}%")


if __name__ == "__main__":
    main()
