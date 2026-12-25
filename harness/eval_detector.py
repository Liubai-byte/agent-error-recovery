#!/usr/bin/env python3
"""Offline detector evaluation (zero cost). Acceptance target stated
before v2 measurement: silent detection >=85% at clean FP <=5%.
Caveat: v2 rules were informed by inspecting misses across C1+C2, so
this is not a pristine held-out estimate; parity split reported as a
sanity check, formal run must report coverage by stratum live."""
import json, sys, collections
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import run_stage2 as rs

ROOT = Path(__file__).resolve().parent.parent
d = json.load(open(ROOT / "data/perturbed_c1_c2.json"))

def traces(r):
    if "valid_paths" in r:
        for vp in r["valid_paths"]:
            yield from vp["execution_trace"]
    else:
        yield from r["execution_trace"]

def evaluate(split_filter=None):
    rows = []
    for split in ("c1", "c2"):
        for mode in ("P0", "P1", "P2", "P3", "P4"):
            tp = fn = fp = tn = 0
            by = collections.defaultdict(lambda: [0, 0])
            seen = set()
            for r in d[split]:
                if r["perturbation_mode"] != mode:
                    continue
                if split_filter and not split_filter(r):
                    continue
                for s in traces(r):
                    key = (r["instance_id"], s["tool_name"],
                           json.dumps(s["output"], sort_keys=True, default=str),
                           s.get("is_perturbed"))
                    if key in seen:
                        continue
                    seen.add(key)
                    bad, _ = rs.anomaly(s["output"])
                    if s.get("is_perturbed"):
                        tp += bad; fn += not bad
                        by[r.get("corruption_type")][0] += bad
                        by[r.get("corruption_type")][1] += 1
                    else:
                        fp += bad; tn += not bad
            rows.append((split, mode, tp, tp + fn, fp, fp + tn, dict(by)))
    return rows

if __name__ == "__main__":
    for label, filt in [("ALL", None),
                        ("task-id even (pseudo-heldout)",
                         lambda r: int(r["task_id"].rsplit("_", 1)[1]) % 2 == 0),
                        ("task-id odd",
                         lambda r: int(r["task_id"].rsplit("_", 1)[1]) % 2 == 1)]:
        print(f"\n== {label}")
        sil_tp = sil_n = 0
        for split, mode, tp, n, fp, cn, by in evaluate(filt):
            det = f"{tp}/{n} {tp/n:.1%}" if n else "-"
            print(f"{split} {mode} detection {det}  clean FP {fp}/{cn} "
                  f"{fp/cn:.1%}" if cn else f"{split} {mode} detection {det}")
            if mode in ("P3", "P4"):
                sil_tp += tp; sil_n += n
                print("   ", {k: f"{v[0]}/{v[1]}" for k, v in
                              sorted(by.items(), key=lambda x: str(x[0]))})
        print(f"silent overall {sil_tp}/{sil_n} {sil_tp/sil_n:.1%}")
