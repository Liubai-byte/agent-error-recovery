#!/usr/bin/env python3
"""Stage 2 analysis: paired interaction contrasts + cluster bootstrap CIs."""
import json, random, statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EPS = [json.loads(l) for l in open(ROOT / "results/stage2/episodes.jsonl")]
done = [e for e in EPS if e.get("status") == "completed" and not e.get("mock")]
incomplete = [e for e in EPS if e.get("status") != "completed"]
CONFIGS = ["Base", "D", "R", "V", "D+R", "D+V"]
TASKS = sorted({e["task_id"] for e in done})
# cell[(task, mode, config)] = success; duplicates must not silently overwrite
cell = {}
for e in done:
    k = (e["task_id"], e["mode"], e["config"])
    assert k not in cell, f"duplicate episode cell {k}"
    cell[k] = int(e["success"])
_expected = {(t, m, c) for t in TASKS for m in ["P1", "P2", "P3", "P4"]
             for c in CONFIGS}
_missing = _expected - set(cell)
if _missing:
    print(f"WARNING missing cells: {sorted(_missing)}")


def rate(tasks, modes, cfg):
    vals = [cell[(t, m, cfg)] for t in tasks for m in modes
            if (t, m, cfg) in cell]
    return sum(vals) / len(vals) if vals else float("nan")


def interactions(tasks):
    out = {}
    for label, modes in [("overall", ["P1", "P2", "P3", "P4"]),
                         ("explicit", ["P1", "P2"]),
                         ("silent", ["P3", "P4"])]:
        r = {c: rate(tasks, modes, c) for c in CONFIGS}
        out[f"DR_{label}"] = (r["D+R"] - r["D"]) - (r["R"] - r["Base"])
        out[f"DV_{label}"] = (r["D+V"] - r["D"]) - (r["V"] - r["Base"])
    out["DR_contrast_silent_minus_explicit"] = out["DR_silent"] - out["DR_explicit"]
    out["DV_contrast_silent_minus_explicit"] = out["DV_silent"] - out["DV_explicit"]
    return out


point = interactions(TASKS)
rng = random.Random(20261224)
boots = defaultdict(list)
for _ in range(10000):
    sample = [rng.choice(TASKS) for _ in TASKS]
    # rate() over resampled task list naturally weights duplicates
    for k, v in interactions(sample).items():
        boots[k].append(v)


def ci(vals):
    vals = sorted(vals)
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals))]


print(f"completed={len(done)} incomplete={len(incomplete)} tasks={len(TASKS)}")
print("\nSuccess counts by config x mode (n=10 per cell):")
print("config  " + "  ".join(f"{m:>6}" for m in ["P1", "P2", "P3", "P4",
      "explicit", "silent", "overall"]))
for c in CONFIGS:
    row = []
    for modes in [["P1"], ["P2"], ["P3"], ["P4"], ["P1", "P2"], ["P3", "P4"],
                  ["P1", "P2", "P3", "P4"]]:
        vals = [cell[(t, m, c)] for t in TASKS for m in modes if (t, m, c) in cell]
        row.append(f"{sum(vals)}/{len(vals)}")
    print(f"{c:<7} " + "  ".join(f"{x:>6}" for x in row))

print("\nInteractions (success-rate difference-in-differences, pp) + 95% cluster-bootstrap CI:")
for k in ["DR_overall", "DR_explicit", "DR_silent",
          "DR_contrast_silent_minus_explicit",
          "DV_overall", "DV_explicit", "DV_silent",
          "DV_contrast_silent_minus_explicit"]:
    lo, hi = ci(boots[k])
    print(f"{k:<38} {point[k]*100:+7.1f}pp  CI [{lo*100:+.1f}, {hi*100:+.1f}]  width {(hi-lo)*100:.1f}pp")

print("\nSecondary by config:")
for c in CONFIGS:
    s = [e for e in done if e["config"] == c]
    perm = [e for e in s if e["duration"] == "permanent"]
    print(f"{c:<5} cost/ep ¥{statistics.mean(e['cost_cny_est'] for e in s):.4f} "
          f"steps {statistics.mean(e['steps'] for e in s):.1f} "
          f"fault_hit {sum(e['fault_hit'] for e in s)}/{len(s)} "
          f"switch_after_perm {sum(e['switched_after_fault'] for e in perm)}/{len(perm)} "
          f"trig_eps D{sum(e['triggers']['D']>0 for e in s)} "
          f"R{sum(e['triggers']['R']>0 for e in s)} V{sum(e['triggers']['V']>0 for e in s)} "
          f"parse_fail {sum(e['parse_failures'] for e in s)}")
for mode in ["P1", "P2", "P3", "P4"]:
    s = [e for e in done if e["mode"] == mode]
    print(f"{mode}: success {sum(e['success'] for e in s)}/{len(s)} "
          f"fault_hit {sum(e['fault_hit'] for e in s)}/{len(s)} "
          f"switch {sum(e['switched_after_fault'] for e in s)}/{len(s)}")
confs = [ev["diagnosis"]["confidence"] for e in done
         for ev in e["module_events"] if ev["module"] == "D"
         and ev["diagnosis"].get("confidence") is not None]
if confs:
    print(f"\nD confidence: n={len(confs)} mean={statistics.mean(confs):.2f} "
          f"median={statistics.median(confs):.2f} "
          f"by kind: " + str({k: round(statistics.mean(v), 2) for k, v in
          ((k, [ev['diagnosis']['confidence'] for e in done if e['fault_kind'] == k
                for ev in e['module_events'] if ev['module'] == 'D'
                and ev['diagnosis'].get('confidence') is not None])
           for k in ('explicit', 'silent')) if v}))
total_cost = sum(e["cost_cny_est"] for e in done)
print(f"\nTotal est cost ¥{total_cost:.3f}; per-episode ¥{total_cost/len(done):.4f}")
# variance of per-task interaction contrast for formal sizing
for pair, cfgs in [("DR", ("D+R", "D", "R", "Base")), ("DV", ("D+V", "D", "V", "Base"))]:
    for label, modes in [("silent", ["P3", "P4"]), ("contrast", None)]:
        per_task = []
        for t in TASKS:
            def inter(ms):
                r = {c: rate([t], ms, c) for c in cfgs}
                return (r[cfgs[0]] - r[cfgs[1]]) - (r[cfgs[2]] - r[cfgs[3]])
            per_task.append(inter(modes) if modes else
                            inter(["P3", "P4"]) - inter(["P1", "P2"]))
        sd = statistics.pstdev(per_task)
        # units (base tasks) for 80% power, alpha .05 two-sided, effect 5pp
        n = ((1.96 + 0.84) * sd / 0.05) ** 2 if sd > 0 else float("nan")
        print(f"{pair} {label}: per-task SD={sd:.3f} -> base tasks for 5pp @80% power ≈ {n:.0f} "
              f"(episodes ≈ {n*4*6:.0f} at 4 modes x 6 configs)")
