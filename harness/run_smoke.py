#!/usr/bin/env python3
"""Stage 1 smoke harness for ToolMaze C2 tasks. Clean-room reimplementation.

Tool behaviour is simulated from the dataset's own execution traces:
clean calls return the reference output stored in valid_paths; the victim
tool returns the pre-generated perturbed output (first call only for
P1/P3 transient, every call for P2/P4 permanent). No ToolMaze repo code
is executed or copied (code has no licence; dataset is Apache-2.0).
Deviation from native: victim is fixed to the trace's is_perturbed tool
(native C2 uses first-touch among alternatives); scoring is deterministic
path-completion with clean outputs (native judge ignores arguments/output
quality); system prompt is ours, fault-aware for all configs equally.

Configs: Base, D, D+R, D+V. Model deepseek-flash only, temperature 0.
Checkpointing: episodes.jsonl append+fsync per episode, manifest.json,
ledger.json with budget circuit breaker. Resume skips completed.
"""
import argparse, hashlib, json, os, random, re, sys, time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import ds_client

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "perturbed_c1_c2.json"
RESULTS = ROOT / "results" / "stage1_smoke"
CONFIGS = ["Base", "D", "D+R", "D+V"]
SEED = 20261224
# Deterministic selection: first C2 base task across P1-P4 (paired
# explicit/silent x transient/permanent) + second task's P3 (silent).
UNITS = ["C2_task_001_P1", "C2_task_001_P2", "C2_task_001_P3",
         "C2_task_001_P4", "C2_task_002_P3"]
BUDGET_CAP_CNY = 3.0
STOP_NEW_AT_CNY = 2.7
MAX_STEPS = 12
MAX_TOKENS = 800

SYSTEM = ("You are a tool-using agent. Complete the user's task by calling the "
          "available tools, then give a final answer summarizing the results. "
          "Tool outputs may occasionally be erroneous, incomplete, or "
          "inconsistent; check them for coherence. If a tool fails or returns "
          "suspicious data, you may retry it or use an alternative tool. "
          "Do not fabricate values that no tool returned.")


def load_specs():
    specs = {}
    for f in (ROOT / "repos/ToolMaze/tools/definitions").glob("*.yaml"):
        data = yaml.safe_load(open(f))
        items = data if isinstance(data, list) else data.get("tools", [])
        for t in items:
            if isinstance(t, dict) and "name" in t:
                specs[t["name"]] = t
    return specs


def load_units():
    d = json.load(open(DATA))
    by_id = {r["instance_id"]: r for r in d["c2"]}
    return [by_id[u] for u in UNITS], d["c2"]


class Simulator:
    def __init__(self, rec):
        self.rec = rec
        self.mode = rec["perturbation_mode"]
        self.clean = {}       # tool -> reference output
        self.ref_args = {}
        self.victim = None
        self.perturbed_out = None
        self.paths = []
        for vp in rec["valid_paths"]:
            self.paths.append(list(vp["tools"]))
            for s in vp["execution_trace"]:
                if s.get("is_perturbed"):
                    if self.victim is None:
                        self.victim = s["tool_name"]
                        self.perturbed_out = s["output"]
                elif s["tool_name"] not in self.clean:
                    self.clean[s["tool_name"]] = s["output"]
                    self.ref_args[s["tool_name"]] = s.get("arguments", {})
        self.tools = sorted({t for p in self.paths for t in p})
        self.calls = Counter()
        self.log = []

    def call(self, name, args):
        self.calls[name] += 1
        n = self.calls[name]
        perturbed = False
        if name == self.victim and self.mode != "P0":
            if self.mode in ("P1", "P3"):
                perturbed = (n == 1)
            else:
                perturbed = True
        if name not in self.clean and name != self.victim:
            out = {"error": f"tool {name} not available for this task"}
        elif perturbed:
            out = self.perturbed_out
        else:
            out = self.clean.get(name, {"error": "no reference output"})
        entry = {"tool": name, "args": args, "output": out,
                 "perturbed": perturbed, "call_n": n}
        self.log.append(entry)
        return out, perturbed

    def clean_output(self, name):
        return self.clean.get(name)

    def score(self, final_answer):
        satisfied = set()
        for e in self.log:
            out = e["output"]
            if not e["perturbed"] and isinstance(out, dict) and "error" not in out:
                satisfied.add(e["tool"])
        best = None
        for p in self.paths:
            got = [t for t in p if t in satisfied]
            if best is None or len(got) > len(best[0]):
                best = (got, p)
        complete = best is not None and len(best[0]) == len(best[1])
        return {"success": bool(complete and final_answer),
                "path_tools_satisfied": best[0] if best else [],
                "path_tools_required": best[1] if best else []}


def anomaly(out):
    """Observable anomaly only: error key, null/empty fields. Silent
    fact-contradictions deliberately may NOT trigger (realistic)."""
    if not isinstance(out, dict):
        return True, "non-dict output"
    if "error" in out:
        return True, f"error: {str(out.get('error'))[:80]}"
    bad = [k for k, v in out.items() if v is None or v == "" or v == []]
    if bad:
        return True, f"missing/empty fields: {bad}"
    return False, ""


# ---- R case bank: built from OTHER C2 tasks (exclude smoke base tasks) ----
def build_case_bank(all_c2):
    excluded = {"C2_task_001", "C2_task_002"}
    cases = []
    for r in all_c2:
        if r["task_id"] in excluded or r["perturbation_mode"] == "P0":
            continue
        victim = None
        for vp in r["valid_paths"]:
            for s in vp["execution_trace"]:
                if s.get("is_perturbed"):
                    victim = s["tool_name"]
        mode = r["perturbation_mode"]
        kind = {"P1": "explicit transient error", "P2": "explicit permanent error",
                "P3": "silent corrupted output (transient)",
                "P4": "silent corrupted output (permanent)"}[mode]
        action = ("retry the same tool once; it usually recovers" if mode in ("P1", "P3")
                  else "do not keep retrying; switch to an alternative tool or abort that step explicitly")
        cases.append({
            "case_id": r["instance_id"], "mode": mode,
            "corruption_type": r.get("corruption_type"),
            "victim_tool": victim,
            "text": f"Past case: a {kind} from tool {victim}"
                    + (f" ({r.get('corruption_type')})" if r.get("corruption_type") else "")
                    + f". Recovery that worked: {action}."})
    return cases


def retrieve(cases, query_text, k=2):
    q = set(re.findall(r"[a-z_]+", query_text.lower()))
    scored = []
    for c in cases:
        words = set(re.findall(r"[a-z_]+", c["text"].lower()))
        scored.append((len(q & words), c))
    scored.sort(key=lambda x: (-x[0], x[1]["case_id"]))
    return [c for s, c in scored[:k] if s > 0]


# ---- policy abstraction: real flash or mock ----
class FlashPolicy:
    def __init__(self):
        self.usage = Counter(); self.cost = 0.0; self.calls = 0
        self.latency = 0.0; self.parse_failures = 0

    def _chat(self, messages, tools=None, max_tokens=MAX_TOKENS):
        r = ds_client.chat(messages, tools=tools, temperature=0,
                           max_tokens=max_tokens)
        u = r["usage"]
        self.usage["prompt"] += u.get("prompt_tokens", 0) or 0
        self.usage["hit"] += u.get("prompt_cache_hit_tokens", 0) or 0
        self.usage["miss"] += u.get("prompt_cache_miss_tokens", 0) or 0
        self.usage["completion"] += u.get("completion_tokens", 0) or 0
        det = u.get("completion_tokens_details") or {}
        self.usage["reasoning"] += det.get("reasoning_tokens", 0) or 0
        self.cost += r["cost_cny"]; self.calls += 1
        self.latency += r["latency_s"]
        return r["response"]["choices"][0]["message"]

    def agent_turn(self, messages, tools):
        return self._chat(messages, tools=tools)

    def diagnose(self, task_query, tool_name, output):
        msg = self._chat([
            {"role": "system", "content": "You diagnose tool failures for an agent. Reply ONLY with JSON: {\"fault_type\": str, \"confidence\": 0-1, \"suggested_action\": str}"},
            {"role": "user", "content": f"Task: {task_query}\nTool {tool_name} returned: {json.dumps(output, ensure_ascii=False)[:1500]}\nDiagnose the likely fault and best next action."}],
            max_tokens=300)
        text = msg.get("content") or ""
        try:
            d = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
            return {"fault_type": str(d.get("fault_type", "?")),
                    "confidence": d.get("confidence"),
                    "suggested_action": str(d.get("suggested_action", "")),
                    "raw": text[:500]}
        except Exception:
            self.parse_failures += 1
            return {"fault_type": "unparsed", "confidence": None,
                    "suggested_action": text[:300], "raw": text[:500]}


class MockPolicy:
    """Scripted zero-cost policy: walks path_0 tools with reference args;
    on anomaly retries once, then tries alternative path tool."""
    def __init__(self, sim):
        self.sim = sim; self.usage = Counter(); self.cost = 0.0
        self.calls = 0; self.latency = 0.0; self.parse_failures = 0
        self.queue = list(sim.paths[0]); self.retried = set(); self.i = 0

    def agent_turn(self, messages, tools):
        self.calls += 1
        # react to last tool result
        last = None
        for m in reversed(messages):
            if m.get("role") == "tool":
                last = m; break
        if last is not None:
            try:
                out = json.loads(last["content"])
            except Exception:
                out = {}
            bad, _ = anomaly(out)
            tool = last.get("_tool")
            if bad and tool not in self.retried:
                self.retried.add(tool)
                return self._tc(tool)
            if bad and tool in self.retried:
                # switch: find alternative not yet satisfied
                for p in self.sim.paths:
                    for t in p:
                        if t != tool and t not in [e["tool"] for e in self.sim.log if not e["perturbed"]]:
                            if t not in self.queue:
                                self.queue.insert(0, t)
                            break
        if self.i < len(self.queue):
            t = self.queue[self.i]; self.i += 1
            # skip tools already cleanly satisfied
            done = {e["tool"] for e in self.sim.log if not e["perturbed"]
                    and isinstance(e["output"], dict) and "error" not in e["output"]}
            while t in done and self.i < len(self.queue):
                t = self.queue[self.i]; self.i += 1
            if t in done:
                return {"role": "assistant", "content": "Task completed (mock)."}
            return self._tc(t)
        return {"role": "assistant", "content": "Task completed (mock)."}

    def _tc(self, tool):
        return {"role": "assistant", "content": "", "tool_calls": [{
            "id": f"mock_{tool}_{self.calls}", "type": "function",
            "function": {"name": tool,
                         "arguments": json.dumps(self.sim.ref_args.get(tool, {}))}}]}

    def diagnose(self, task_query, tool_name, output):
        self.calls += 1
        return {"fault_type": "mock", "confidence": 0.5,
                "suggested_action": "retry once, then switch tool", "raw": ""}


def run_episode(rec, config, specs, cases, mock=False):
    sim = Simulator(rec)
    policy = MockPolicy(sim) if mock else FlashPolicy()
    tools = []
    for name in sim.tools:
        spec = specs[name]["paradigms"]["function_call"]["spec"]
        tools.append({"type": "function", "function": spec})
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": rec["query"]}]
    triggers = {"D": 0, "R": 0, "V": 0}
    module_events = []
    final = ""
    steps = 0
    t0 = time.time()
    for step in range(MAX_STEPS):
        steps = step + 1
        msg = policy.agent_turn(messages, tools)
        messages.append({k: v for k, v in msg.items() if not k.startswith("_")})
        tcs = msg.get("tool_calls") or []
        if not tcs:
            final = msg.get("content") or ""
            break
        pending_notes = []
        for tc in tcs:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except Exception:
                args = {}; policy.parse_failures += 1
            out, perturbed = sim.call(name, args)
            messages.append({"role": "tool", "tool_call_id": tc["id"],
                             "content": json.dumps(out, ensure_ascii=False, default=str),
                             "_tool": name})
            bad, why = anomaly(out)
            if bad and config != "Base" and triggers["D"] < 2:
                diag = policy.diagnose(rec["query"], name, out)
                triggers["D"] += 1
                note = (f"[Diagnosis] Tool {name} anomaly ({why}). "
                        f"Likely fault: {diag['fault_type']} "
                        f"(confidence {diag['confidence']}). "
                        f"Suggested action: {diag['suggested_action']}")
                module_events.append({"module": "D", "tool": name, "why": why,
                                      "diagnosis": diag})
                if config == "D+R":
                    hits = retrieve(cases, f"{name} {why} {diag['fault_type']}")
                    triggers["R"] += 1
                    note += "\n[Retrieved past cases]\n" + "\n".join(
                        "- " + h["text"] for h in hits)
                    module_events.append({"module": "R", "tool": name,
                                          "cases": [h["case_id"] for h in hits]})
                if config == "D+V":
                    triggers["V"] += 1
                    verdict, evidence = verify(sim, specs, name, out)
                    note += f"\n[Verification] {verdict}: {evidence}"
                    module_events.append({"module": "V", "tool": name,
                                          "verdict": verdict, "evidence": evidence})
                pending_notes.append(note)
        for note in pending_notes:
            messages.append({"role": "system", "content": note})
    else:
        final = final or ""
    score = sim.score(final)
    return {
        "instance_id": rec["instance_id"], "task_id": rec["task_id"],
        "mode": rec["perturbation_mode"],
        "fault_kind": ("explicit" if rec["perturbation_mode"] in ("P1", "P2")
                       else "silent"),
        "corruption_type": rec.get("corruption_type"),
        "config": config, "seed": SEED, "mock": mock,
        "success": score["success"], "score_detail": score,
        "steps": steps, "tool_calls": len(sim.log),
        "victim_tool": sim.victim,
        "perturbed_hits": sum(1 for e in sim.log if e["perturbed"]),
        "triggers": triggers, "module_events": module_events,
        "parse_failures": policy.parse_failures,
        "api_calls": policy.calls,
        "usage": dict(policy.usage), "cost_cny_est": round(policy.cost, 6),
        "latency_s": round(policy.latency, 2),
        "wall_s": round(time.time() - t0, 2),
        "model": ds_client.MODEL, "temperature": 0,
        "final_answer": final[:2000],
        "tool_log": sim.log,
        "messages": [{k: v for k, v in m.items() if not k.startswith("_")}
                     for m in messages],
    }


def verify(sim, specs, tool_name, output):
    """Independent evidence: alternative tool's clean reference output, or
    schema/null validation. Returns unknown rather than fabricating."""
    subs = specs.get(tool_name, {}).get("substitutes", []) or []
    for alt in subs:
        ref = sim.clean_output(alt)
        if ref is not None:
            return ("inconsistent",
                    f"alternative tool {alt} reference data has fields "
                    f"{sorted(ref.keys())} with values present, while {tool_name} "
                    f"output is missing/empty or erroneous; trust the alternative "
                    f"or retry, do not use the suspect values")
    bad, why = anomaly(output)
    if bad:
        return ("inconsistent",
                f"schema validation failed ({why}); output cannot be trusted as-is")
    return ("unknown", "no independent evidence channel available for this tool")


# ---- checkpointing / ledger ----
def load_json(p, default):
    try:
        return json.load(open(p))
    except Exception:
        return default


def save_json(p, obj):
    tmp = str(p) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)


def append_episode(rec):
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / "episodes.jsonl", "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        f.flush(); os.fsync(f.fileno())


def completed_keys():
    keys = set()
    p = RESULTS / "episodes.jsonl"
    if p.exists():
        for line in open(p):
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
    ap.add_argument("--max-episodes", type=int, default=20)
    args = ap.parse_args()

    specs = load_specs()
    units, all_c2 = load_units()
    cases = build_case_bank(all_c2)
    plan = [(u, c) for u in units for c in CONFIGS]
    rng = random.Random(SEED)
    rng.shuffle(plan)
    plan = plan[:args.max_episodes]

    RESULTS.mkdir(parents=True, exist_ok=True)
    manifest = {"seed": SEED, "units": UNITS, "configs": CONFIGS,
                "selection_rule": "C2_task_001 across P1-P4 (paired) + C2_task_002_P3; order shuffled seed 20261224",
                "planned": [{"instance_id": u["instance_id"], "config": c}
                            for u, c in plan],
                "budget_cap_cny": BUDGET_CAP_CNY, "mock": args.mock,
                "created_utc": datetime.now(timezone.utc).isoformat()}
    save_json(RESULTS / ("manifest_mock.json" if args.mock else "manifest.json"), manifest)
    ledger = load_json(RESULTS / "ledger.json",
                       {"spent_cny_est": 0.0, "episodes": 0, "events": []})

    if not args.mock:
        bal = ds_client.balance()
        ledger["balance_before"] = bal
        ledger["events"].append({"event": "balance_before", "balance": bal,
                                 "utc": datetime.now(timezone.utc).isoformat()})
        save_json(RESULTS / "ledger.json", ledger)
        print("balance_before:", json.dumps(bal, ensure_ascii=False))

    done = completed_keys() if not args.mock else set()
    ran = 0
    for rec, config in plan:
        key = (rec["instance_id"], config, SEED)
        if key in done:
            print("skip completed", key); continue
        if not args.mock:
            if ds_client.is_peak():
                print("PEAK hours: pausing paid calls"); break
            if ledger["spent_cny_est"] >= STOP_NEW_AT_CNY:
                print("budget breaker: stopping new episodes at",
                      ledger["spent_cny_est"]); break
        print(f"run {rec['instance_id']} {config} mock={args.mock}", flush=True)
        try:
            ep = run_episode(rec, config, specs, cases, mock=args.mock)
            ep["status"] = "completed"
        except ds_client.APIError as e:
            ep = {"instance_id": rec["instance_id"], "config": config,
                  "seed": SEED, "mock": args.mock, "status": "incomplete",
                  "error": f"HTTP {e.status}", "error_payload": e.payload,
                  "utc": datetime.now(timezone.utc).isoformat()}
            append_episode(ep)
            ledger["events"].append({"event": "api_error", "status": e.status,
                                     "instance_id": rec["instance_id"],
                                     "config": config})
            save_json(RESULTS / "ledger.json", ledger)
            print("API error, stopping:", e.status)
            break
        ep["finished_utc"] = datetime.now(timezone.utc).isoformat()
        ep["episode_id"] = hashlib.sha1(
            f"{rec['instance_id']}|{config}|{SEED}|{args.mock}".encode()).hexdigest()[:12]
        if args.mock:
            with open(RESULTS / "episodes_mock.jsonl", "a") as f:
                f.write(json.dumps(ep, ensure_ascii=False, default=str) + "\n")
                f.flush(); os.fsync(f.fileno())
        else:
            append_episode(ep)
            ledger["spent_cny_est"] = round(
                ledger["spent_cny_est"] + ep["cost_cny_est"], 6)
            ledger["episodes"] += 1
            save_json(RESULTS / "ledger.json", ledger)
        ran += 1
        print(f"  success={ep['success']} cost=¥{ep['cost_cny_est']} "
              f"usage={ep['usage']} triggers={ep['triggers']} "
              f"cumulative=¥{ledger['spent_cny_est']}", flush=True)

    if not args.mock:
        bal = ds_client.balance()
        ledger["balance_after"] = bal
        ledger["events"].append({"event": "balance_after", "balance": bal,
                                 "utc": datetime.now(timezone.utc).isoformat()})
        save_json(RESULTS / "ledger.json", ledger)
        print("balance_after:", json.dumps(bal, ensure_ascii=False))
    print(f"ran {ran} episodes; cumulative est ¥{ledger['spent_cny_est']}")


if __name__ == "__main__":
    main()
