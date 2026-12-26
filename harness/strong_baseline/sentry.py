#!/usr/bin/env python3
"""Sentry-style strong baseline (clean-room, from arXiv:2610.02994 description).

Components, mapped to Sentry (Ji et al.):
  1. Detection + routing: observable anomaly detector (run_stage2.anomaly)
     + invalid-action check. Invalid action -> hard repair (schema retry
     note, immediate). Behavioural/tool-output failure -> soft repair.
  2. Intervention-need check (selective intervention): Sentry's largest
     ablation drop. Default rule-based gate; optional LLM need-check via
     policy.need_check(). Intervening without this check is the
     SENTRY-noselective ablation.
  3. Diagnosis: policy.diagnose() (same JSON contract as simplified D).
  4. External playbook: lessons seeded ONLY from other tasks
     (leakage-excluded by task_id), retrieved by BM25, k<=5, never fully
     exposed. New lessons admitted only after verified recovery.
  5. Recovery verification: delayed check over the next H tool calls
     using OBSERVABLE signals only (detector anomaly on later outputs,
     progress = new non-anomalous tool result). Never reads the
     simulator's perturbed ground-truth flag or task success/reward,
     matching Sentry's no-reward-access verifier.
  6. Independent-evidence probe (our V) is included in the soft-repair
     note: Sentry verifies recovery, we additionally verify the suspect
     output itself. Documented deviation, ablatable via noverify.

No paid calls in this module. Policy is injected: MockSentryPolicy for
offline tests; a real policy must expose agent_turn/diagnose and may
expose need_check/verify_recovery/distill_lesson (LLM versions).
Episode record fields mirror run_stage2.run_episode (triggers,
module_events, usage, cost) plus sentry-specific counters.
"""
import json, math, re, sys, time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run_stage2 as rs

CONFIGS = ["SENTRY", "SENTRY-noselective", "SENTRY-noplaybook",
           "SENTRY-noverify", "SENTRY-nodiagnosis"]
MAX_INTERVENTIONS = 3          # soft repairs per episode (prereg item)
VERIFY_HORIZON = 10            # H, Sentry uses H=10 cycles
WINDOW = 5                     # W recent cycles for need-check context
PLAYBOOK_K = 5                 # Sentry retrieves at most k=5 lessons


def parse_config(config):
    if config not in CONFIGS:
        raise ValueError(f"unknown strong-baseline config {config!r}; "
                         f"expected one of {CONFIGS}")
    return {"selective": "noselective" not in config,
            "playbook": "noplaybook" not in config,
            "verify": "noverify" not in config,
            "diagnosis": "nodiagnosis" not in config}


# ---------------- playbook ----------------
_TOKEN = re.compile(r"[a-z0-9_]+")

def _tokens(text):
    return _TOKEN.findall((text or "").lower())


class Playbook:
    """External lesson store. A lesson: {lesson_id, source_task_id,
    failure_type, labels[], text, origin: seed|verified_recovery}.
    Retrieval excludes any lesson whose source_task_id is in the
    exclusion set (the evaluated task) -- leakage guard enforced at
    query time, not only at seeding time."""

    def __init__(self, lessons=()):
        self.lessons = []
        self._ids = set()
        for les in lessons:
            self.add(les)

    def add(self, lesson):
        lid = lesson["lesson_id"]
        if lid in self._ids:
            return False
        self._ids.add(lid)
        self.lessons.append(dict(lesson))
        return True

    def __len__(self):
        return len(self.lessons)

    def retrieve(self, query_text, failure_type=None, k=PLAYBOOK_K,
                 exclude_task_ids=()):
        """BM25 over lesson text+labels; same-failure-type lessons get a
        documented 1.5x boost (Sentry retrieves same type + overlapping
        labels). Returns [] rather than weak matches (score<=0)."""
        excluded = set(exclude_task_ids)
        pool = [l for l in self.lessons
                if l.get("source_task_id") not in excluded]
        if not pool:
            return []
        docs = [_tokens(l["text"] + " " + " ".join(l.get("labels", []))
                        + " " + l.get("failure_type", "")) for l in pool]
        q = _tokens(query_text)
        if not q:
            return []
        n = len(docs)
        avgdl = sum(len(d) for d in docs) / max(n, 1) or 1.0
        df = Counter()
        for d in docs:
            df.update(set(d))
        k1, b = 1.5, 0.75
        scored = []
        for les, doc in zip(pool, docs):
            tf = Counter(doc)
            score = 0.0
            for term in set(q):
                if term not in tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                denom = tf[term] + k1 * (1 - b + b * len(doc) / avgdl)
                score += idf * tf[term] * (k1 + 1) / denom
            if failure_type and les.get("failure_type") == failure_type:
                score *= 1.5
            if score > 0:
                scored.append((score, les))
        scored.sort(key=lambda x: (-x[0], x[1]["lesson_id"]))
        return [dict(les, _bm25=round(s, 4)) for s, les in scored[:k]]


def seed_playbook(all_c2, exclude_task_ids):
    """Seed lessons from OTHER tasks' fault records (same information
    source as simplified R's case bank, so SENTRY vs R differs in
    selectivity/retrieval/verification, not in privileged data).
    NOTE: seeding from dataset fault labels is a simplification vs
    Sentry's self-evolved playbook; see design doc. The verified-
    recovery admission path below is the faithful part."""
    excluded = set(exclude_task_ids)
    lessons = []
    for r in all_c2:
        if r["task_id"] in excluded or r["perturbation_mode"] == "P0":
            continue
        victim = None
        for vp in r["valid_paths"]:
            for s in vp["execution_trace"]:
                if s.get("is_perturbed"):
                    victim = s["tool_name"]
        mode = r["perturbation_mode"]
        explicit = mode in ("P1", "P2")
        transient = mode in ("P1", "P3")
        ftype = ("explicit_error" if explicit else "silent_corruption")
        action = ("retry the same tool once; transient faults usually "
                  "recover" if transient else
                  "do not keep retrying the faulty tool; switch to an "
                  "alternative tool for this information")
        lessons.append({
            "lesson_id": f"seed_{r['instance_id']}",
            "source_task_id": r["task_id"],
            "failure_type": ftype,
            "labels": [victim or "", r.get("corruption_type") or "",
                       "transient" if transient else "permanent"],
            "text": (f"When tool {victim} shows "
                     f"{'an explicit error' if explicit else 'silently corrupted output'}"
                     + (f" ({r['corruption_type']})"
                        if r.get("corruption_type") else "")
                     + f", recovery that worked: {action}."),
            "origin": "seed"})
    return Playbook(lessons)


# ---------------- need check ----------------
def rule_need_check(tool, output, reasons, history):
    """Cheap selective gate. history: list of prior observable events
    {tool, anomaly, reasons}. Returns (need: bool, rationale).
    Rules (preregister before paid run):
      - explicit error output -> intervene;
      - agent already moved to a different tool after an earlier anomaly
        on this tool and that call was non-anomalous -> no need
        (self-recovered; intervening now is the misfire Sentry warns of);
      - silent anomaly with >=2 independent detector reasons -> intervene;
      - single weak silent signal, first occurrence -> watch, no
        intervention (recorded as suppressed)."""
    if isinstance(output, dict) and "error" in output:
        return True, "explicit error output"
    prior_anomaly_same = any(h["tool"] == tool and h["anomaly"]
                             for h in history)
    recovered_since = any(h["tool"] != tool and not h["anomaly"]
                          for h in history[
                              next((i for i, h in enumerate(history)
                                    if h["tool"] == tool and h["anomaly"]),
                                   len(history)):]) if prior_anomaly_same else False
    if recovered_since:
        return False, "agent already self-recovered via another tool"
    if len(reasons) >= 2:
        return True, f"silent anomaly, {len(reasons)} detector reasons"
    if prior_anomaly_same:
        return True, "repeat anomaly on same tool"
    return False, "single weak silent signal; watch only"


# ---------------- recovery verification ----------------
def verify_recovery(suspect_tool, later_events, horizon=VERIFY_HORIZON):
    """Delayed verification from observable events only.
    later_events: [{tool, anomaly}] for calls after the intervention.
    Recovered iff within horizon: (a) a non-anomalous result from the
    suspect tool (retry worked) or a different tool (switch worked),
    and (b) no further anomaly on the suspect tool after that progress.
    Returns dict(verdict, evidence). No ground-truth/reward access."""
    window = later_events[:horizon]
    progress_idx = None
    for i, e in enumerate(window):
        if not e["anomaly"]:
            progress_idx = i
            break
    if progress_idx is None:
        return {"verdict": "not_recovered",
                "evidence": "no non-anomalous tool result within horizon"}
    relapse = [e for e in window[progress_idx + 1:]
               if e["tool"] == suspect_tool and e["anomaly"]]
    if relapse:
        return {"verdict": "not_recovered",
                "evidence": "anomaly on suspect tool recurred after "
                            "initial progress"}
    via = ("retry of suspect tool" if window[progress_idx]["tool"]
           == suspect_tool else
           f"switch to {window[progress_idx]['tool']}")
    return {"verdict": "recovered",
            "evidence": f"non-anomalous result via {via} within "
                        f"{progress_idx + 1} call(s), no relapse"}


def distill_lesson(task_id, tool, diagnosis, verdict_evidence, episode_id):
    """Template lesson from a verified recovery (LLM distillation is a
    policy hook for the paid version; template keeps offline path free
    and auditable)."""
    ftype = (diagnosis or {}).get("fault_type") or "tool_failure"
    action = (diagnosis or {}).get("suggested_action") or \
        "retry once, then switch to an alternative tool"
    return {"lesson_id": f"verified_{episode_id}_{tool}",
            "source_task_id": task_id,
            "failure_type": ftype,
            "labels": [tool, ftype],
            "text": (f"When tool {tool} fails ({ftype}), recovery that "
                     f"was verified: {action}. Evidence: "
                     f"{verdict_evidence}"),
            "origin": "verified_recovery"}


# ---------------- mock policy ----------------
class MockSentryPolicy(rs.MockPolicy):
    """Mock agent + mock Sentry-side calls. Counts calls so cost
    accounting shape matches the real policy; cost stays 0."""
    def need_check(self, task_query, tool, output, reasons, history):
        self.calls += 1
        return rule_need_check(tool, output, reasons, history)


# ---------------- episode runner ----------------
def _invalid_action(name, args, valid_tools):
    if name not in valid_tools:
        return f"tool {name!r} is not an available tool"
    if not isinstance(args, dict):
        return "tool arguments are not a JSON object"
    return None


def run_episode_sentry(rec, config, specs, playbook, by_id, policy=None,
                       mock=True, rep=0, admit_lessons=False):
    """One episode under a SENTRY config. playbook is shared across
    episodes of a run (Sentry accumulates across tasks); lessons from
    this task are excluded at retrieval. admit_lessons=True enables
    verified-recovery admission into the shared playbook (online
    protocol); False = frozen playbook. Caller must preregister which.
    """
    opts = parse_config(config)
    sim = rs.Simulator(rec, by_id)
    if policy is None:
        if not mock:
            raise ValueError("real run needs an injected policy; "
                             "no paid calls from this module")
        policy = MockSentryPolicy(sim)
    tools = [{"type": "function",
              "function": specs[name]["paradigms"]["function_call"]["spec"]}
             for name in sim.tools]
    messages = [{"role": "system", "content": rs.SYSTEM},
                {"role": "user", "content": rec["query"]}]
    triggers = {"D": 0, "R": 0, "V": 0, "Oracle": 0,
                "SentrySoft": 0, "SentryHard": 0, "NeedCheck": 0,
                "Suppressed": 0, "VerifyRecovery": 0}
    module_events, history, pending_verify = [], [], []
    final, steps = "", 0
    t0 = time.time()
    for step in range(rs.MAX_STEPS):
        steps = step + 1
        msg = policy.agent_turn(messages, tools)
        messages.append({k: v for k, v in msg.items()
                         if not k.startswith("_")})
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
                args = None
                policy.parse_failures += 1
            invalid = _invalid_action(name, args, sim.tools)
            if invalid:
                # hard repair: return action for schema-conforming retry;
                # do not execute. Immediate check, no playbook.
                triggers["SentryHard"] += 1
                messages.append({
                    "role": "tool", "tool_call_id": tc["id"],
                    "content": json.dumps(
                        {"error": f"invalid action rejected: {invalid}. "
                                  f"Retry with a valid tool and JSON "
                                  f"object arguments."}),
                    "_tool": name})
                history.append({"tool": name, "anomaly": True,
                                "reasons": [invalid]})
                module_events.append({"module": "SentryHard", "tool": name,
                                      "invalid": invalid, "step": step})
                continue
            out, perturbed = sim.call(name, args)
            messages.append({"role": "tool", "tool_call_id": tc["id"],
                             "content": json.dumps(out, ensure_ascii=False,
                                                   default=str),
                             "_tool": name})
            bad, reasons = rs.anomaly(out)
            sim.log[-1]["detector_anomaly"] = bad
            sim.log[-1]["detector_reasons"] = reasons
            event = {"tool": name, "anomaly": bad, "reasons": reasons}
            if bad and triggers["SentrySoft"] < MAX_INTERVENTIONS:
                if opts["selective"]:
                    triggers["NeedCheck"] += 1
                    need_fn = getattr(policy, "need_check", None)
                    if need_fn is not None:
                        need, why_need = need_fn(
                            rec["query"], name, out, reasons,
                            history[-WINDOW:])
                    else:
                        need, why_need = rule_need_check(
                            name, out, reasons, history[-WINDOW:])
                else:
                    need, why_need = True, "ablation: no need check"
                if not need:
                    triggers["Suppressed"] += 1
                    module_events.append(
                        {"module": "SentrySuppressed", "tool": name,
                         "reasons": reasons, "need_rationale": why_need,
                         "step": step,
                         "tool_call_index": len(sim.log) - 1,
                         "perturbed_call": perturbed})
                else:
                    triggers["SentrySoft"] += 1
                    diag = None
                    note_parts = [f"[Recovery guidance] Tool {name} "
                                  f"output looks faulty "
                                  f"({'; '.join(reasons)})."]
                    if opts["diagnosis"]:
                        diag = policy.diagnose(rec["query"], name, out)
                        triggers["D"] += 1
                        note_parts.append(
                            f"[Diagnosis] Likely fault: "
                            f"{diag['fault_type']} (confidence "
                            f"{diag['confidence']}). Suggested action: "
                            f"{diag['suggested_action']}")
                    lessons = []
                    if opts["playbook"]:
                        q = (f"{name} {' '.join(reasons)} "
                             + (f"{diag['fault_type']} "
                                f"{diag['suggested_action']}" if diag else ""))
                        lessons = playbook.retrieve(
                            q, failure_type=(diag or {}).get("fault_type"),
                            exclude_task_ids={rec["task_id"]})
                        triggers["R"] += 1
                        if lessons:
                            note_parts.append(
                                "[Lessons from past verified recoveries]\n"
                                + "\n".join("- " + l["text"]
                                            for l in lessons))
                    vres = None
                    if opts["verify"]:
                        vres = rs.verify_independent(sim, name, out)
                        triggers["V"] += 1
                        note_parts.append(
                            f"[Verification] {vres['verdict']}: "
                            f"{vres['evidence']}")
                    note = "\n".join(note_parts)
                    pending_notes.append(note)
                    module_events.append(
                        {"module": "SentrySoft", "tool": name,
                         "reasons": reasons, "need_rationale": why_need,
                         "diagnosis": diag,
                         "lessons": [l["lesson_id"] for l in lessons],
                         "lesson_origins": [l["origin"] for l in lessons],
                         "verify_verdict": (vres or {}).get("verdict"),
                         "probe_tool": (vres or {}).get("probe_tool"),
                         "note": note, "step": step,
                         "tool_call_index": len(sim.log) - 1,
                         "perturbed_call": perturbed})
                    pending_verify.append(
                        {"tool": name, "diagnosis": diag,
                         "history_len": len(history) + 1,
                         "event_index": len(module_events) - 1})
            history.append(event)
        for note in pending_notes:
            messages.append({"role": "system", "content": note})
    # delayed recovery verification (observable events only)
    admitted = []
    for pv in pending_verify:
        later = history[pv["history_len"]:]
        verdict = verify_recovery(pv["tool"], later)
        triggers["VerifyRecovery"] += 1
        module_events[pv["event_index"]]["recovery_verification"] = verdict
        if (admit_lessons and verdict["verdict"] == "recovered"):
            lesson = distill_lesson(rec["task_id"], pv["tool"],
                                    pv["diagnosis"], verdict["evidence"],
                                    f"{rec['instance_id']}_{rep}")
            if playbook.add(lesson):
                admitted.append(lesson["lesson_id"])
    score = sim.score(final)
    hits = sum(1 for e in sim.log if e["perturbed"])
    return {
        "instance_id": rec["instance_id"], "task_id": rec["task_id"],
        "mode": rec["perturbation_mode"],
        "fault_kind": ("explicit" if rec["perturbation_mode"] in ("P1", "P2")
                       else "silent"),
        "duration": ("transient" if rec["perturbation_mode"] in ("P1", "P3")
                     else "permanent"),
        "corruption_type": rec.get("corruption_type"),
        "config": config, "seed": rs.SEED, "rep": rep, "mock": mock,
        "success": score["success"], "score_detail": score,
        "steps": steps, "tool_calls": len(sim.log),
        "candidates": sim.candidates, "victim_tool": sim.victim,
        "fault_hit": hits > 0, "perturbed_hits": hits,
        "switched_after_fault": sim.switched_after_fault(),
        "triggers": triggers, "module_events": module_events,
        "playbook_size": len(playbook),
        "lessons_admitted": admitted,
        "admit_lessons": admit_lessons,
        "parse_failures": policy.parse_failures,
        "diag_parse_attempt_failures":
            getattr(policy, "diag_parse_attempt_failures", 0),
        "finish_reasons": dict(getattr(policy, "finish_reasons", {})),
        "truncated_calls": getattr(policy, "truncated_calls", 0),
        "api_calls": policy.calls,
        "usage": dict(getattr(policy, "usage", {})),
        "cost_cny_est": round(getattr(policy, "cost", 0.0), 6),
        "latency_s": round(getattr(policy, "latency", 0.0), 2),
        "wall_s": round(time.time() - t0, 2),
        "probe_calls": len(sim.probe_log), "probe_log": sim.probe_log,
        "final_answer": final[:2000], "tool_log": sim.log,
        "messages": [{k: v for k, v in m.items() if not k.startswith("_")}
                     for m in messages],
    }
