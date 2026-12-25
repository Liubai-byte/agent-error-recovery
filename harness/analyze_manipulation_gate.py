#!/usr/bin/env python3
"""Analyse manipulation gate vs pre-registered criteria.
reports/manipulation_gate_design.md. Descriptive + paired cluster
bootstrap (base task) CIs; no significance fishing."""
import json, random, statistics as st
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results" / "manipulation_gate"
CONFIGS = ["Base", "D", "R", "V", "D+R", "D+V", "Oracle"]


def load():
    rows, incomplete = [], []
    for line in open(RES / "episodes.jsonl"):
        r = json.loads(line)
        (rows if r.get("status") == "completed" and not r.get("mock")
         else incomplete).append(r)
    return rows, incomplete


def rate(rows):
    return (sum(r["success"] for r in rows), len(rows),
            (sum(r["success"] for r in rows) / len(rows)) if rows else None)


def boot_diff(rows, a, b, modes=None, reps=10000, seed=20261226):
    """Paired success-rate diff a-b, cluster bootstrap over base tasks."""
    cells = defaultdict(dict)
    for r in rows:
        if modes and r["mode"] not in modes:
            continue
        cells[(r["task_id"], r["mode"])][r["config"]] = r["success"]
    tasks = sorted({t for t, _ in cells})
    def diff(task_list):
        da = [cells[k][a] - cells[k][b] for k in cells
              if k[0] in task_list and a in cells[k] and b in cells[k]]
        # weight by task multiplicity
        vals = []
        for t in task_list:
            vals += [cells[k][a] - cells[k][b] for k in cells
                     if k[0] == t and a in cells[k] and b in cells[k]]
        return sum(vals) / len(vals) if vals else None
    point = diff(tasks)
    rng = random.Random(seed)
    boots = []
    for _ in range(reps):
        sample = [rng.choice(tasks) for _ in tasks]
        d = diff(sample)
        if d is not None:
            boots.append(d)
    boots.sort()
    lo, hi = boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots))]
    return point, lo, hi


def pp(x):
    return f"{100*x:+.1f}pp" if x is not None else "n/a"


def main():
    rows, incomplete = load()
    out = []
    def P(s=""):
        print(s); out.append(s)
    P(f"completed={len(rows)} incomplete={len(incomplete)}")
    P("\n== success by config (overall / explicit / silent / permanent / transient) ==")
    for c in CONFIGS:
        cr = [r for r in rows if r["config"] == c]
        parts = []
        for label, sel in [("all", cr),
                           ("expl", [r for r in cr if r["fault_kind"] == "explicit"]),
                           ("sil", [r for r in cr if r["fault_kind"] == "silent"]),
                           ("perm", [r for r in cr if r["duration"] == "permanent"]),
                           ("trans", [r for r in cr if r["duration"] == "transient"])]:
            s, n, rt = rate(sel)
            parts.append(f"{label} {s}/{n}={rt:.0%}" if rt is not None else f"{label} -")
        strict = sum(r["score_detail"].get("strict_arg_success", False) for r in cr)
        ans = sum(r["score_detail"].get("answer_contains_clean_numeric", False) for r in cr)
        P(f"{c:7s} " + "  ".join(parts) + f"  strict {strict}/{len(cr)} ansnum {ans}/{len(cr)}")

    P("\n== criterion 1: headroom Oracle-Base ==")
    d_all = boot_diff(rows, "Oracle", "Base")
    d_perm = boot_diff(rows, "Oracle", "Base", modes=("P2", "P4"))
    d_sil = boot_diff(rows, "Oracle", "Base", modes=("P3", "P4"))
    for label, d in [("overall", d_all), ("permanent", d_perm), ("silent", d_sil)]:
        P(f"Oracle-Base {label}: {pp(d[0])} 95%CI [{pp(d[1])}, {pp(d[2])}]")
    c1 = (d_all[0] >= 0.15) or (d_perm[0] >= 0.20)
    P(f"CRITERION 1 {'PASS' if c1 else 'FAIL'} (need >=+15pp overall or >=+20pp permanent)")

    P("\n== criterion 2: module efficacy ==")
    eff = {}
    for c in ["D", "V", "R", "D+R", "D+V"]:
        d = boot_diff(rows, c, "Base")
        eff[c] = d[0]
        cap = (d[0] / d_all[0]) if d_all[0] and d_all[0] > 0 else None
        P(f"{c}-Base: {pp(d[0])} 95%CI [{pp(d[1])}, {pp(d[2])}]"
          + (f" capture={cap:.2f} of oracle gain" if cap is not None else ""))
    for pair, a, b in [("D+R vs D", "D+R", "D"), ("D+V vs D", "D+V", "D"),
                       ("D+R vs R", "D+R", "R"), ("D+V vs V", "D+V", "V")]:
        d = boot_diff(rows, a, b)
        P(f"{pair}: {pp(d[0])} 95%CI [{pp(d[1])}, {pp(d[2])}]")
    def captures(c):
        return d_all[0] and d_all[0] > 0 and eff[c] / d_all[0] >= 1/3
    c2 = any(captures(c) or eff[c] >= 0.10 for c in ("D", "V"))
    P(f"CRITERION 2 {'PASS' if c2 else 'FAIL'} (need D or V capture >=1/3 oracle gain or >=+10pp vs Base)")

    P("\n== criterion 3: adherence / instrumentation ==")
    P("switch-to-alternative after fault, permanent modes, fault-hit eps:")
    for c in CONFIGS:
        sel = [r for r in rows if r["config"] == c
               and r["duration"] == "permanent" and r["fault_hit"]]
        sw = sum(r["switched_after_fault"] for r in sel)
        P(f"  {c:7s} {sw}/{len(sel)}" + (f"={sw/len(sel):.0%}" if sel else ""))
    P("switch after first module/oracle note (permanent, note injected):")
    for c in CONFIGS:
        n = sw = 0
        for r in rows:
            if r["config"] != c or r["duration"] != "permanent":
                continue
            evs = [e for e in r["module_events"]]
            if not evs:
                continue
            idx = min(e.get("tool_call_index", 0) for e in evs)
            alts = [x for x in r["candidates"] if x != r["victim_tool"]]
            n += 1
            if any(e["tool"] in alts for e in r["tool_log"][idx + 1:]):
                sw += 1
        if n:
            P(f"  {c:7s} {sw}/{n}={sw/n:.0%}")
    # diagnosis parse failures by stratum (final, after retry)
    for kind in ("explicit", "silent"):
        evs = [e for r in rows if r["fault_kind"] == kind
               for e in r["module_events"] if e["module"] == "D"]
        fails = sum(1 for e in evs
                    if e["diagnosis"].get("parse_status") == "failed")
        P(f"diagnosis parse failure {kind}: {fails}/{len(evs)}"
          + (f"={fails/len(evs):.1%}" if evs else ""))
    # detector coverage: perturbed calls detected; clean FP
    for kind in ("explicit", "silent"):
        pert = [e for r in rows if r["fault_kind"] == kind
                for e in r["tool_log"] if e["perturbed"]]
        det = sum(1 for e in pert if e.get("detector_anomaly"))
        P(f"detector coverage {kind} (perturbed calls): {det}/{len(pert)}"
          + (f"={det/len(pert):.1%}" if pert else ""))
    clean = [e for r in rows for e in r["tool_log"] if not e["perturbed"]]
    fp = sum(1 for e in clean if e.get("detector_anomaly"))
    P(f"detector clean-call FP: {fp}/{len(clean)}={fp/len(clean):.1%}" if clean else "no clean calls")
    # episode-level silent trigger coverage (any module trigger / oracle excl)
    sil = [r for r in rows if r["fault_kind"] == "silent"
           and r["config"] in ("D", "R", "V", "D+R", "D+V") and r["fault_hit"]]
    trig = sum(1 for r in sil if sum(r["triggers"][m] for m in "DRV") > 0)
    P(f"silent fault-hit eps with >=1 module trigger: {trig}/{len(sil)}"
      + (f"={trig/len(sil):.1%}" if sil else ""))
    vevs = [e for r in rows for e in r["module_events"] if e["module"] == "V"]
    vc = Counter(e["verdict"] for e in vevs)
    P(f"V verdicts: {dict(vc)} unknown rate "
      + (f"{vc.get('unknown',0)/len(vevs):.1%}" if vevs else "n/a"))
    fh = sum(r["fault_hit"] for r in rows)
    P(f"fault-hit rate: {fh}/{len(rows)}={fh/len(rows):.1%}")
    for c in CONFIGS:
        sel = [r for r in rows if r["config"] == c]
        P(f"  fault-hit {c}: {sum(r['fault_hit'] for r in sel)}/{len(sel)}")

    P("\n== criterion 4: R retrieval quality ==")
    revs = [e for r in rows for e in r["module_events"] if e["module"] == "R"]
    tot = same_kind = same_mode = 0
    kind_of = {"P1": "explicit", "P2": "explicit", "P3": "silent", "P4": "silent"}
    for r in rows:
        for e in r["module_events"]:
            if e["module"] != "R":
                continue
            for m in e.get("case_modes", []):
                tot += 1
                if kind_of.get(m) == r["fault_kind"]:
                    same_kind += 1
                if m == r["mode"]:
                    same_mode += 1
    P(f"retrieved cases {tot}, same fault-kind {same_kind} "
      f"({same_kind/tot:.0%}) same mode {same_mode} ({same_mode/tot:.0%})"
      if tot else "no R retrievals")

    P("\n== criterion 5: cost / time ==")
    costs = [r["cost_cny_est"] for r in rows]
    walls = [r["wall_s"] for r in rows]
    P(f"cost/ep mean ¥{st.mean(costs):.5f} median ¥{st.median(costs):.5f} "
      f"total est ¥{sum(costs):.3f}")
    for c in CONFIGS:
        sel = [r for r in rows if r["config"] == c]
        P(f"  {c:7s} ¥{st.mean([r['cost_cny_est'] for r in sel]):.5f}/ep "
          f"wall {st.mean([r['wall_s'] for r in sel]):.1f}s/ep")
    P(f"wall/ep mean {st.mean(walls):.1f}s median {st.median(walls):.1f}s "
      f"sum {sum(walls)/60:.1f} min sequential for {len(rows)} eps")
    # Stage 3: 6 configs (no oracle), mean cost over those configs
    s3 = [r for r in rows if r["config"] != "Oracle"]
    mc, mw = st.mean([r["cost_cny_est"] for r in s3]), st.mean([r["wall_s"] for r in s3])
    P(f"Stage3 projection (7200 eps, 6 configs): cost ¥{7200*mc:.0f} "
      f"sequential wall {7200*mw/3600:.1f}h; at concurrency 4 ~{7200*mw/3600/4:.1f}h, "
      f"8 ~{7200*mw/3600/8:.1f}h (if API/memory allow)")
    ledger = json.load(open(RES / "ledger.json"))
    P(f"ledger spent est ¥{ledger['spent_cny_est']} episodes {ledger['episodes']}")
    for ev in ledger["events"]:
        if ev["event"] in ("balance_before", "balance_after"):
            P(f"{ev['event']}: {json.dumps(ev['balance'], ensure_ascii=False)}")

    P(f"\nGATE: criterion1 {'PASS' if c1 else 'FAIL'}, "
      f"criterion2 {'PASS' if c2 else 'FAIL'} (criterion3 thresholds in report)")
    (ROOT / "reports" / "manipulation_gate_analysis.txt").write_text(
        "\n".join(out) + "\n")


if __name__ == "__main__":
    main()
