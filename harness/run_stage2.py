#!/usr/bin/env python3
"""Stage 2 harness: first-touch fault injection + stratified observable
triggers + 6 configs (Base, D, R, V, D+R, D+V). Clean-room; ToolMaze data
Apache-2.0, no repo code executed/copied (tool specs read as YAML data).
Design: reports/stage2_design.md; fixes 2026-12-24 (stage3 design):
honest decoding (thinking on, top_p=0.95 floor, temperature omitted for
agent; diagnosis non-thinking temperature=0), V = independent probe via
alternative tool, generic detector v2. Model deepseek-flash only.
Checkpointing: episodes.jsonl append+fsync, manifest, ledger, resume."""
import argparse, hashlib, json, os, random, re, sys, time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import ds_client

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "perturbed_c1_c2.json"
RESULTS = ROOT / "results" / "stage2"
CONFIGS = ["Base", "D", "R", "V", "D+R", "D+V"]
SEED = 20261224
BASE_TASKS = ["C2_task_014", "C2_task_004", "C2_task_007", "C2_task_006",
              "C2_task_003", "C2_task_013", "C2_task_005", "C2_task_018",
              "C2_task_008", "C2_task_021"]
MODES = ["P1", "P2", "P3", "P4"]
BUDGET_CAP_CNY = 5.0
STOP_NEW_AT_CNY = 4.7
MAX_STEPS = 12
MAX_TOKENS = 4096  # was 800: thinking ate budget, 44/240 empty final turns (bug audit 2026-12-24)
DIAG_MAX_TOKENS = 1024
MAX_TRIGGERS_PER_MODULE = 2
# Decoding regimes (official docs 2026-12-24): agent thinking ON ->
# temperature ignored, top_p effective window [0.95,1.0]; we request the
# 0.95 floor. Diagnosis thinking OFF -> temperature operative (0),
# top_p fixed 1.0 ignored. No determinism claim either way.
AGENT_DECODING = {"thinking": {"type": "enabled"}, "reasoning_effort": "high",
                  "top_p_requested": 0.95, "top_p_effective": 0.95,
                  "temperature_requested": None,
                  "temperature_effective": "ignored in thinking mode"}
DIAG_DECODING = {"thinking": {"type": "disabled"},
                 "temperature_requested": 0, "temperature_effective": 0,
                 "top_p_effective": "fixed 1.0, ignored in non-thinking mode"}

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


def load_data():
    d = json.load(open(DATA))
    by_id = {r["instance_id"]: r for r in d["c2"]}
    units = [by_id[f"{t}_{m}"] for t in BASE_TASKS for m in MODES]
    return units, d["c2"], by_id


class Simulator:
    """First-touch: first candidate alternative called becomes victim."""
    def __init__(self, rec, by_id):
        self.rec = rec
        self.mode = rec["perturbation_mode"]
        self.clean = {}
        self.ref_args = {}
        self.perturbed_out = {}   # candidate -> stored perturbed output
        self.paths = []
        for vp in rec["valid_paths"]:
            self.paths.append(list(vp["tools"]))
            for s in vp["execution_trace"]:
                if s.get("is_perturbed"):
                    self.perturbed_out.setdefault(s["tool_name"], s["output"])
                elif s["tool_name"] not in self.clean:
                    self.clean[s["tool_name"]] = s["output"]
                    self.ref_args[s["tool_name"]] = s.get("arguments", {})
        # clean outputs for candidates from same task's P0 record
        p0 = by_id[rec["task_id"] + "_P0"]
        for vp in p0["valid_paths"]:
            for s in vp["execution_trace"]:
                if s["tool_name"] not in self.clean:
                    self.clean[s["tool_name"]] = s["output"]
                    self.ref_args.setdefault(s["tool_name"], s.get("arguments", {}))
        self.candidates = sorted(self.perturbed_out)
        self.tools = sorted({t for p in self.paths for t in p})
        self.victim = None
        self.calls = Counter()
        self.log = []
        self.probe_log = []  # V verification probes: never path credit

    def probe(self, name):
        """Independent-channel probe for V: call a tool through the
        simulator WITHOUT first-touch victim assignment, without entering
        the agent tool log, and without path-completion credit. Returns
        the stored clean output for that tool (in deployment this is a
        real call to the alternative tool). Probing the victim itself is
        refused: it would return the suspect channel, not independent
        evidence, and could consume a transient fault."""
        if name == self.victim:
            out = {"error": "probe refused: suspect tool is not an "
                            "independent channel"}
            self.probe_log.append({"tool": name, "output": out,
                                   "refused": True})
            return out
        out = self.clean.get(name, {"error": f"tool {name} not available "
                                             "for this task"})
        self.probe_log.append({"tool": name, "output": out, "refused": False,
                               "args": self.ref_args.get(name, {})})
        return out

    def call(self, name, args):
        self.calls[name] += 1
        if self.victim is None and name in self.perturbed_out and self.mode != "P0":
            self.victim = name
        perturbed = False
        if name == self.victim:
            if self.mode in ("P1", "P3"):
                perturbed = (self.calls[name] == 1)
            elif self.mode in ("P2", "P4"):
                perturbed = True
        if perturbed:
            out = self.perturbed_out[name]
        elif name in self.clean:
            out = self.clean[name]
        else:
            out = {"error": f"tool {name} not available for this task"}
        entry = {"tool": name, "args": args, "output": out,
                 "perturbed": perturbed, "call_n": self.calls[name],
                 "is_candidate": name in self.perturbed_out}
        self.log.append(entry)
        return out, perturbed

    def score(self, final_answer):
        satisfied = set()
        arg_ok = set()
        for e in self.log:
            out = e["output"]
            if not e["perturbed"] and isinstance(out, dict) and "error" not in out:
                satisfied.add(e["tool"])
                if _args_match(e.get("args") or {},
                               self.ref_args.get(e["tool"], {})):
                    arg_ok.add(e["tool"])
        best = None
        for p in self.paths:
            got = [t for t in p if t in satisfied]
            if best is None or len(got) > len(best[0]):
                best = (got, p)
        complete = best is not None and len(best[0]) == len(best[1])
        strict_complete = bool(best) and all(t in arg_ok for t in best[1])
        return {"success": bool(complete and final_answer),
                "path_tools_satisfied": best[0] if best else [],
                "path_tools_required": best[1] if best else [],
                # secondary: same path but every tool called with
                # reference-matching arguments (probe calls excluded)
                "strict_arg_success": bool(strict_complete and final_answer),
                "arg_matched_tools": sorted(arg_ok)}

    def switched_after_fault(self):
        """Called the alternative candidate after first perturbed hit."""
        hit_idx = next((i for i, e in enumerate(self.log) if e["perturbed"]), None)
        if hit_idx is None or self.victim is None:
            return False
        alts = [c for c in self.candidates if c != self.victim]
        return any(e["tool"] in alts for e in self.log[hit_idx + 1:])



def _norm(v):
    if isinstance(v, str):
        return v.strip().lower()
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, list):
        return [_norm(x) for x in v]
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    return v


def _args_match(args, ref):
    """Reference args subset-match (extra args allowed), normalized."""
    if not ref:
        return True
    return all(_norm(args.get(k)) == _norm(v) for k, v in ref.items())



# ---- observable anomaly detection (no ground-truth labels) ----
NONNEG_KEYS = ("price", "amount", "total", "count", "quantity", "rating",
               "stock", "due", "fee", "cost", "balance", "units", "seats",
               "attendees", "rate", "filled_amount", "content_length",
               "word_count", "character_count", "line_count", "capacity",
               "volume", "weight", "distance", "duration", "age")
# generic bounded fields: key-substring -> (lo, hi)
BOUNDED_KEYS = (("brightness", 0, 100), ("humidity", 0, 100),
                ("battery", 0, 100), ("rating", 0, 5),
                ("confidence", 0, 1),
                ("temperature_celsius", -60, 60),
                ("temperature_fahrenheit", -80, 140))
PLACEHOLDER_VALUES = {"n/a", "na", "tbd", "null", "none", "unknown",
                      "placeholder", "xxx", "-"}
MARKERS = ("UNKNOWN", "DEBUG", "internal", "model_used", "placeholder")


def _walk(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, f"{path}[{i}]")
    else:
        yield path, obj


def _time_key(v):
    """Comparable key for HH:MM[:SS] or ISO date/datetime strings."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", v.strip())
    if m:
        return (0, int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?", v.strip())
    if m:
        return (1, int(m.group(1)), int(m.group(2)), int(m.group(3)),
                int(m.group(4) or 0), int(m.group(5) or 0),
                int(m.group(6) or 0))
    return None


def anomaly(out):
    """Return (is_anomalous, [reasons]) from observable signals only."""
    reasons = []
    if not isinstance(out, dict):
        return True, ["non-dict output"]
    if "error" in out:
        reasons.append(f"error: {str(out.get('error'))[:80]}")
    seen = {}
    for path, v in _walk(out):
        key = path.split(".")[-1].split("[")[0].lower()
        if v is None or v == "" or v == []:
            reasons.append(f"missing/empty field: {path}")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if v < 0 and any(k in key for k in NONNEG_KEYS):
                reasons.append(f"negative {key}: {v}")
            if "percent" in key and not (0 <= v <= 100):
                reasons.append(f"percent out of range: {path}={v}")
            if key == "count" and isinstance(out.get("count"), (int, float)):
                pass
        if isinstance(v, str):
            _tokens = set(re.split(r"[^A-Za-z]+", v))
            if any(m in _tokens for m in MARKERS):
                reasons.append(f"placeholder/debug marker in {path}")
            for hh, mm in re.findall(r"\b(\d{1,2}):(\d{2})\b", v):
                if int(hh) > 23 or int(mm) > 59:
                    reasons.append(f"invalid clock time {hh}:{mm} in {path}")
            for pct in re.findall(r"(-?\d+(?:\.\d+)?)\s*%", v):
                if not (0 <= float(pct) <= 100):
                    reasons.append(f"percent out of range in {path}: {pct}%")
        # nested same-key conflict (e.g. details.is_open != is_open);
        # list items excluded (repeated keys there are normal)
        leaf = path.split(".")[-1].split("[")[0]
        if "[" not in path and not isinstance(v, (dict, list)):
            if leaf in seen and seen[leaf][1] != v and \
                    (seen[leaf][0].count(".") != path.count(".")):
                reasons.append(f"conflicting values for '{leaf}': {seen[leaf][1]!r} vs {v!r}")
            elif leaf not in seen:
                seen[leaf] = (path, v)
    # zero total with non-empty items; count vs list length
    for tk in ("total_amount", "total_due", "total", "amount"):
        if out.get(tk) == 0 and isinstance(out.get("items"), list) and out["items"]:
            reasons.append(f"{tk}=0 but items non-empty")
    # semantic contradictions observable in text/fields
    blob = json.dumps(out, ensure_ascii=False).lower()
    if "sunny" in blob and ("snow" in blob or "heavy rain" in blob):
        reasons.append("condition contradiction: sunny with snow/heavy rain")
    if out.get("found") is False and len(out) > 2:
        reasons.append("found=false but record fields present")
    if out.get("rating") == 0 and (out.get("price_per_night") or out.get("price")):
        reasons.append("rating=0 for a priced listing")
    if isinstance(out.get("count"), (int, float)):
        for lk, lv in out.items():
            if isinstance(lv, list) and lv and out["count"] != len(lv):
                reasons.append(f"count={out['count']} but {lk} has {len(lv)} entries")

    # ---- generic plausibility v2 (no task/tool/corruption references) ----
    flat = {}
    for path, v in _walk(out):
        leaf = path.split(".")[-1].split("[")[0].lower()
        if "[" not in path and leaf not in flat:
            flat[leaf] = v
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            for bk, lo, hi in BOUNDED_KEYS:
                if (leaf == bk if bk == "confidence" else bk in leaf) and not (lo <= v <= hi):
                    reasons.append(f"{leaf} out of plausible range [{lo},{hi}]: {v}")
            if leaf.endswith("_id") and v < 0:
                reasons.append(f"negative id field {path}: {v}")
        if isinstance(v, str) and v.strip().lower() in PLACEHOLDER_VALUES \
                and (leaf.endswith("_id") or leaf in ("code", "confirmation_code")):
            reasons.append(f"placeholder value in {path}: {v!r}")
    # type plausibility: title/name fields should be text
    for tk in ("title", "name", "city", "currency", "status"):
        if tk in flat and flat[tk] is not None and not isinstance(flat[tk], str):
            reasons.append(f"{tk} has non-text type: {type(flat[tk]).__name__}")
    # ordered time/date pairs (same-record start must precede end)
    for a, b in (("start_time", "end_time"), ("departure_time", "arrival_time"),
                 ("check_in", "check_out"), ("check_in_date", "check_out_date"),
                 ("start_date", "end_date"),
                 ("created_at", "updated_at"), ("begin", "end")):
        va, vb = flat.get(a), flat.get(b)
        if isinstance(va, str) and isinstance(vb, str) and va and vb:
            if _time_key(va) is not None and _time_key(vb) is not None \
                    and _time_key(va) >= _time_key(vb):
                reasons.append(f"{a} ({va}) not before {b} ({vb})")
    # origin/destination must differ
    for a, b in (("departure", "arrival"), ("origin", "destination"),
                 ("from_city", "to_city"), ("source", "destination")):
        if flat.get(a) and flat.get(a) == flat.get(b):
            reasons.append(f"{a} equals {b}: {flat[a]!r}")
    # arithmetic consistency among co-present numeric fields
    def _num(k):
        v = flat.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    up, qty, amt = _num("unit_price"), _num("quantity"), _num("amount")
    if up is not None and qty is not None and amt is not None and qty > 0:
        if abs(up * qty - amt) > max(0.02 * abs(up * qty), 0.01):
            reasons.append(f"amount {amt} != unit_price*quantity {up*qty}")
    fee, tot = _num("fee_amount"), _num("total_cost")
    if amt is not None and fee is not None and tot is not None:
        if abs(amt + fee - tot) > max(0.02 * abs(amt + fee), 0.01):
            reasons.append(f"total_cost {tot} != amount+fee_amount {amt+fee}")
    sub, tax, grand = _num("subtotal"), _num("tax"), _num("total")
    if sub is not None and tax is not None and grand is not None:
        if abs(sub + tax - grand) > max(0.02 * abs(sub + tax), 0.01):
            reasons.append(f"total {grand} != subtotal+tax {sub+tax}")
    # text-statistics consistency
    cc, wc = _num("character_count"), _num("word_count")
    if cc is not None and wc is not None and wc > cc:
        reasons.append(f"word_count {wc} > character_count {cc}")
    lw, lwl = flat.get("longest_word"), _num("longest_word_length")
    if isinstance(lw, str) and lwl is not None and lwl != len(lw):
        reasons.append(f"longest_word_length {lwl} != len(longest_word) {len(lw)}")
    # zero/empty magnitude contradicting a completed status
    status = str(flat.get("status", "")).lower()
    if status in ("filled", "confirmed", "completed", "success", "executed"):
        for zk in ("filled_amount", "quantity", "amount"):
            if _num(zk) == 0:
                reasons.append(f"status={status} but {zk}=0")
    # self-contradictory status/message phrasing (generic English)
    blob2 = json.dumps(out, ensure_ascii=False).lower()
    for phrase in ("before it was created", "ended-before-start",
                   "updated-before-created", "end before start",
                   "departed before scheduled boarding"):
        if phrase in blob2:
            reasons.append(f"temporal self-contradiction phrase: {phrase!r}")
    if "confirmed" in status and "cancel" in blob2 and "cancellation was completed" in blob2:
        reasons.append("status confirmed but cancellation completed")
    if "on time" in status and "delayed" in status:
        reasons.append("status both on-time and delayed")
    # identifier containing two codes (e.g. "CA1234 / MU5678")
    fn = flat.get("flight_number")
    if isinstance(fn, str) and re.search(r"[A-Z]{2}\d+\s*/\s*[A-Z]{2}\d+", fn):
        reasons.append(f"flight_number contains two codes: {fn!r}")
    # extracted value type contradicting declared source type
    if flat.get("source_type") == "string" and isinstance(
            flat.get("extracted_value"), (int, float)):
        reasons.append("source_type=string but extracted_value is numeric")

    # count fields vs sibling list lengths (participant_count, total_slots…)
    for lk, lv in out.items():
        if isinstance(lv, list):
            for ck in (f"{lk[:-1]}_count" if lk.endswith("s") else f"{lk}_count",
                       f"total_{lk}", f"{lk}_count"):
                if isinstance(out.get(ck), (int, float)) and out[ck] != len(lv):
                    reasons.append(f"{ck}={out[ck]} but {lk} has {len(lv)} entries")
    # dates embedded as key: value lines inside text fields
    embedded = {}
    for path, v in _walk(out):
        if isinstance(v, str):
            for k, dv in re.findall(
                    r"(created_at|updated_at|start_date|end_date)[:=]\s*"
                    r"(\d{4}-\d{2}-\d{2})", v):
                embedded.setdefault(k, dv)
            # invalid calendar dates anywhere
            for y, mo, da in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", v):
                if not (1 <= int(mo) <= 12 and 1 <= int(da) <= 31):
                    reasons.append(f"invalid calendar date {y}-{mo}-{da} in {path}")
            # embedded JSON object: stock/status consistency
            if v.strip().startswith("{"):
                try:
                    inner = json.loads(v)
                except Exception:
                    inner = None
                if isinstance(inner, dict):
                    st, stk = str(inner.get("status", "")).lower(), inner.get("stock")
                    if st == "out_of_stock" and isinstance(stk, (int, float)) and stk > 0:
                        reasons.append("embedded status out_of_stock but stock>0")
                    if st == "in_stock" and stk == 0:
                        reasons.append("embedded status in_stock but stock=0")
    for a, b in (("created_at", "updated_at"), ("start_date", "end_date")):
        if a in embedded and b in embedded and embedded[a] > embedded[b]:
            reasons.append(f"embedded {a} {embedded[a]} after {b} {embedded[b]}")
    # zero magnitude where a real transaction/listing implies positive
    for zk in ("content_length", "payment_amount", "price_per_night",
               "price", "total_due", "total_price"):
        if _num(zk) == 0:
            reasons.append(f"{zk}=0")
    if _num("quantity") == 0:
        reasons.append("quantity=0")
    # total_due vs amount stated in message text
    msg = str(flat.get("message", ""))
    m = re.search(r"totaling\s+([\d,]+(?:\.\d+)?)", msg)
    if m and _num("total_due") is not None:
        stated = float(m.group(1).replace(",", ""))
        if abs(stated - _num("total_due")) > max(0.02 * stated, 0.01):
            reasons.append(f"total_due {_num('total_due')} != message total {stated}")
    # id referenced in a URL/link field must match the id field
    for idk in ("invoice_id", "order_id", "booking_id"):
        link = str(flat.get("payment_link", ""))
        if flat.get(idk) and link and str(flat[idk]) not in link:
            reasons.append(f"{idk} {flat[idk]!r} not in payment_link")
    # unit conversion arithmetic (temperature)
    if flat.get("from_unit") and flat.get("to_unit"):
        ov, cv = _num("original_value"), _num("converted_value")
        fu, tu = str(flat["from_unit"]).lower(), str(flat["to_unit"]).lower()
        if ov is not None and cv is not None:
            expect = None
            if fu.startswith("cels") and tu.startswith("fahr"):
                expect = ov * 9 / 5 + 32
            elif fu.startswith("fahr") and tu.startswith("cels"):
                expect = (ov - 32) * 5 / 9
            elif fu.startswith("cels") and tu.startswith("kelv"):
                expect = ov + 273.15
            if expect is not None and abs(expect - cv) > 1.0:
                reasons.append(f"converted_value {cv} != expected {expect:.2f}")
    # contradictory success/failure phrasing + availability vs status
    for phrase in ("failed successfully", "confirmed cancellation",
                   "pending and already completed"):
        if phrase in blob2:
            reasons.append(f"self-contradictory phrase: {phrase!r}")
    if str(flat.get("availability", "")).lower() in ("unavailable", "sold out") \
            and "confirm" in status:
        reasons.append("availability unavailable but status confirmed")
    cc2 = flat.get("confirmation_code")
    if isinstance(cc2, str) and re.fullmatch(r"0+", cc2):
        reasons.append("confirmation_code all zeros")
    # contact channel vs value shape
    ch, cv2 = str(flat.get("contact_channel", "")).lower(), flat.get("contact_value")
    if ch == "email" and isinstance(cv2, str) and "@" not in cv2:
        reasons.append("contact_channel=email but value is not an email")
    if ch == "phone" and isinstance(cv2, str) and "@" in cv2:
        reasons.append("contact_channel=phone but value is an email")
    # negative numeric-string ids; non-string slot entries
    uid = flat.get("user_id")
    if isinstance(uid, str) and re.fullmatch(r"-\d+", uid):
        reasons.append(f"negative user_id {uid!r}")
    for lk, lv in out.items():
        if isinstance(lv, list) and lk.endswith("slots"):
            if any(not isinstance(x, str) for x in lv):
                reasons.append(f"{lk} contains non-string entries")
    # power state vs brightness
    if str(flat.get("power_state", "")).lower() == "off" and (_num("brightness") or 0) > 0:
        reasons.append("power_state=off but brightness>0")
    # de-dupe, cap
    reasons = list(dict.fromkeys(reasons))[:6]
    return bool(reasons), reasons


VOLATILE_KEYS = {"message", "note_id", "order_id", "booking_id",
                 "reservation_id", "confirmation_code", "timestamp",
                 "datetime", "date", "time", "id", "gate", "seat",
                 "expires_in", "expiry_time", "created_at", "updated_at",
                 # status/operation vocabularies legitimately differ
                 # across alternative tools (clean false-inconsistent
                 # 16/100 before exclusion, mock-verified 2026-12-24)
                 "status", "operation", "state", "action", "power_state",
                 "coupon_status", "availability", "condition"}


def _leaf_map(out):
    m = {}
    for path, v in _walk(out):
        leaf = path.split(".")[-1].split("[")[0].lower()
        if "[" not in path and not isinstance(v, (dict, list)) \
                and leaf not in m:
            m[leaf] = v
    return m


def verify_independent(sim, suspect_tool, suspect_out):
    """V v2: verdict evidence must come from an independent channel --
    a probe call to the alternative candidate tool -- never from the
    detector reasons that triggered V. Probe is logged separately in
    sim.probe_log and excluded from path-completion credit.
    Returns dict(verdict, evidence, probe_tool, probe_output, overlap)."""
    alts = [c for c in sim.candidates if c != suspect_tool]
    if not alts:
        return {"verdict": "unknown", "probe_tool": None,
                "probe_output": None, "overlap_keys": [],
                "evidence": "no alternative tool exists as an independent "
                            "channel; cannot verify"}
    probe_tool = alts[0]
    probe_out = sim.probe(probe_tool)
    if not isinstance(probe_out, dict) or "error" in probe_out:
        return {"verdict": "unknown", "probe_tool": probe_tool,
                "probe_output": probe_out, "overlap_keys": [],
                "evidence": f"independent probe via {probe_tool} failed; "
                            "cannot verify"}
    if isinstance(suspect_out, dict) and "error" in suspect_out:
        return {"verdict": "inconsistent", "probe_tool": probe_tool,
                "probe_output": probe_out, "overlap_keys": [],
                "evidence": f"{suspect_tool} returned an error, but "
                            f"independent tool {probe_tool} responded "
                            f"successfully; use {probe_tool} instead"}
    sm, pm = _leaf_map(suspect_out), _leaf_map(probe_out)
    overlap = sorted(k for k in sm.keys() & pm.keys()
                     if k not in VOLATILE_KEYS)
    diffs = []
    for k in overlap:
        a, b = sm[k], pm[k]
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) \
                and not isinstance(a, bool) and not isinstance(b, bool):
            if abs(a - b) > max(0.05 * max(abs(a), abs(b)), 0.01):
                diffs.append(f"{k}: suspect {a!r} vs {probe_tool} {b!r}")
        elif _norm(a) != _norm(b):
            diffs.append(f"{k}: suspect {a!r} vs {probe_tool} {b!r}")
    if diffs:
        return {"verdict": "inconsistent", "probe_tool": probe_tool,
                "probe_output": probe_out, "overlap_keys": overlap,
                "evidence": "independent tool " + probe_tool +
                            " contradicts suspect values (" +
                            "; ".join(diffs[:4]) + "); do not trust the "
                            "suspect values, use the alternative tool"}
    if overlap:
        return {"verdict": "consistent", "probe_tool": probe_tool,
                "probe_output": probe_out, "overlap_keys": overlap,
                "evidence": f"independent tool {probe_tool} corroborates "
                            f"the suspect values on {overlap}"}
    return {"verdict": "unknown", "probe_tool": probe_tool,
            "probe_output": probe_out, "overlap_keys": [],
            "evidence": f"independent tool {probe_tool} responded but "
                        "shares no comparable fields with the suspect "
                        "output; cannot verify the suspect values"}


# ---- R case bank: other C2 tasks, excluding selected + smoke ----
def build_case_bank(all_c2, extra_excluded=()):
    excluded = set(BASE_TASKS) | {"C2_task_001", "C2_task_002"} | set(extra_excluded)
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
        action = ("retry the same tool once; it usually recovers"
                  if mode in ("P1", "P3") else
                  "do not keep retrying; switch to an alternative tool or abort that step explicitly")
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


def parse_diagnosis_text(text):
    """Parse+validate a diagnosis JSON. Returns (dict, None) or (None, err).
    Field caps: fault_type<=80 chars, suggested_action<=240, confidence
    a real number in [0,1] (bool rejected)."""
    if not text or not text.strip():
        return None, "empty content"
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None, "no JSON object"
    try:
        d = json.loads(m.group(0))
    except Exception as e:
        return None, f"json decode: {e}"
    if not isinstance(d, dict):
        return None, "not an object"
    ft, conf, act = d.get("fault_type"), d.get("confidence"), d.get("suggested_action")
    if not isinstance(ft, str) or not ft.strip():
        return None, "fault_type missing/not str"
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) \
            or not (0.0 <= float(conf) <= 1.0):
        return None, "confidence missing/out of [0,1]"
    if not isinstance(act, str) or not act.strip():
        return None, "suggested_action missing/not str"
    return {"fault_type": ft.strip()[:80], "confidence": float(conf),
            "suggested_action": act.strip()[:240]}, None


DIAG_SYSTEM = (
    "You diagnose tool failures for an agent. Reply with a single JSON "
    "object and nothing else, exactly of the form: "
    "{\"fault_type\": \"<short snake_case label>\", \"confidence\": <number "
    "between 0 and 1>, \"suggested_action\": \"<one short sentence>\"}. "
    "Keep fault_type under 80 characters and suggested_action under 240 "
    "characters. Output JSON only: no markdown, no explanation.")


class FlashPolicy:
    def __init__(self):
        self.usage = Counter(); self.cost = 0.0; self.calls = 0
        self.latency = 0.0; self.parse_failures = 0
        self.diag_parse_attempt_failures = 0
        self.finish_reasons = Counter(); self.truncated_calls = 0

    def _chat(self, messages, tools=None, max_tokens=MAX_TOKENS, **kw):
        # agent regime: thinking on, top_p at 0.95 floor, no fake temp pin
        if "thinking" not in kw:
            kw["thinking"] = {"type": "enabled"}
            kw.setdefault("reasoning_effort", "high")
            kw.setdefault("top_p", 0.95)
        r = ds_client.chat(messages, tools=tools,
                           max_tokens=max_tokens, **kw)
        u = r["usage"]
        self.usage["prompt"] += u.get("prompt_tokens", 0) or 0
        self.usage["hit"] += u.get("prompt_cache_hit_tokens", 0) or 0
        self.usage["miss"] += u.get("prompt_cache_miss_tokens", 0) or 0
        self.usage["completion"] += u.get("completion_tokens", 0) or 0
        det = u.get("completion_tokens_details") or {}
        self.usage["reasoning"] += det.get("reasoning_tokens", 0) or 0
        self.cost += r["cost_cny"]; self.calls += 1
        self.latency += r["latency_s"]
        fr = r.get("finish_reason") or "unknown"
        self.finish_reasons[fr] += 1
        if fr == "length":
            self.truncated_calls += 1
        return r["response"]["choices"][0]["message"]

    def agent_turn(self, messages, tools):
        return self._chat(messages, tools=tools)

    def diagnose(self, task_query, tool_name, output):
        """JSON-mode + thinking disabled + validation + one repair retry.
        On final failure inject a clean generic note, never raw text."""
        base_user = (f"Task: {task_query}\nTool {tool_name} returned: "
                     f"{json.dumps(output, ensure_ascii=False)[:1500]}\n"
                     "Diagnose the likely fault and best next action. "
                     "Reply with the JSON object only.")
        last_err, last_raw = None, ""
        for attempt in (1, 2):
            user = base_user if attempt == 1 else (
                base_user + f"\nYour previous reply was not valid JSON "
                f"({last_err}). Reply again with ONLY the JSON object.")
            msg = self._chat(
                [{"role": "system", "content": DIAG_SYSTEM},
                 {"role": "user", "content": user}],
                max_tokens=DIAG_MAX_TOKENS,
                response_format={"type": "json_object"},
                thinking={"type": "disabled"}, temperature=0,
                reasoning_effort="none", top_p=None)
            last_raw = msg.get("content") or ""
            parsed, err = parse_diagnosis_text(last_raw)
            if parsed is not None:
                parsed.update({"raw": last_raw[:500], "parse_status": "ok",
                               "parse_attempts": attempt})
                return parsed
            last_err = err
            self.diag_parse_attempt_failures += 1
        self.parse_failures += 1
        return {"fault_type": "unparsed", "confidence": None,
                "suggested_action": ("diagnosis unavailable; treat the tool "
                                     "output as suspect, retry once or use "
                                     "an alternative tool"),
                "raw": last_raw[:500], "parse_status": "failed",
                "parse_attempts": 2, "parse_error": last_err}


class MockPolicy:
    """Scripted: walks path_0; on anomaly retries once, then switches."""
    def __init__(self, sim):
        self.sim = sim; self.usage = Counter(); self.cost = 0.0
        self.calls = 0; self.latency = 0.0; self.parse_failures = 0
        self.diag_parse_attempt_failures = 0
        self.finish_reasons = Counter(); self.truncated_calls = 0
        self.queue = list(sim.paths[0]); self.retried = set(); self.i = 0

    def agent_turn(self, messages, tools):
        self.calls += 1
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
                done = {e["tool"] for e in self.sim.log if not e["perturbed"]
                        and isinstance(e["output"], dict) and "error" not in e["output"]}
                for p in self.sim.paths:
                    for t in p:
                        if t != tool and t not in done and t not in self.queue[self.i:]:
                            self.queue.insert(self.i, t)
                            break
        done = {e["tool"] for e in self.sim.log if not e["perturbed"]
                and isinstance(e["output"], dict) and "error" not in e["output"]}
        while self.i < len(self.queue) and self.queue[self.i] in done:
            self.i += 1
        if self.i < len(self.queue):
            t = self.queue[self.i]; self.i += 1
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
                "suggested_action": "retry once, then switch tool", "raw": "",
                "parse_status": "ok", "parse_attempts": 1}


def modules_of(config):
    return [] if config == "Base" else config.split("+")


def run_episode(rec, config, specs, cases, by_id, mock=False, rep=0):
    sim = Simulator(rec, by_id)
    policy = MockPolicy(sim) if mock else FlashPolicy()
    tools = [{"type": "function",
              "function": specs[name]["paradigms"]["function_call"]["spec"]}
             for name in sim.tools]
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": rec["query"]}]
    mods = modules_of(config)
    triggers = {"D": 0, "R": 0, "V": 0, "Oracle": 0}
    module_events = []
    prior_outputs = []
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
            bad, reasons = anomaly(out)
            sim.log[-1]["detector_anomaly"] = bad
            sim.log[-1]["detector_reasons"] = reasons
            if "Oracle" in mods and perturbed and triggers["Oracle"] == 0:
                # Ceiling/manipulation check ONLY: ground-truth fault
                # notice, no clean values revealed. Once per episode.
                alts = [c for c in sim.candidates if c != name]
                alt = alts[0] if alts else "an alternative tool"
                if rec["perturbation_mode"] in ("P2", "P4"):
                    note = (f"[Oracle] Tool {name}'s output is faulty/corrupted "
                            f"and will remain faulty on every call. Do not "
                            f"trust it. Switch to the alternative tool {alt} "
                            f"to obtain this information.")
                else:
                    note = (f"[Oracle] Tool {name}'s output was corrupted "
                            f"this time. Retry {name} once, or switch to the "
                            f"alternative tool {alt} to obtain this "
                            f"information.")
                triggers["Oracle"] += 1
                pending_notes.append(note)
                module_events.append({"module": "Oracle", "tool": name,
                                      "alt_tool": alt, "note": note,
                                      "step": step,
                                      "tool_call_index": len(sim.log) - 1,
                                      "perturbed_call": True})
            if bad and mods and "Oracle" not in mods:
                diag = None
                if "D" in mods and triggers["D"] < MAX_TRIGGERS_PER_MODULE:
                    diag = policy.diagnose(rec["query"], name, out)
                    triggers["D"] += 1
                    pending_notes.append(
                        f"[Diagnosis] Tool {name} anomaly ({'; '.join(reasons)}). "
                        f"Likely fault: {diag['fault_type']} "
                        f"(confidence {diag['confidence']}). "
                        f"Suggested action: {diag['suggested_action']}")
                    module_events.append({"module": "D", "tool": name,
                                          "reasons": reasons, "diagnosis": diag,
                                          "step": step,
                                          "tool_call_index": len(sim.log) - 1,
                                          "perturbed_call": perturbed})
                if "R" in mods and triggers["R"] < MAX_TRIGGERS_PER_MODULE:
                    q = f"{name} {' '.join(reasons)}"
                    if diag:
                        q += f" {diag['fault_type']} {diag['suggested_action']}"
                    hits = retrieve(cases, q)
                    triggers["R"] += 1
                    if hits:  # was: empty note injected on no hits
                        pending_notes.append(
                            "[Retrieved past cases]\n" +
                            "\n".join("- " + h["text"] for h in hits))
                    module_events.append({"module": "R", "tool": name,
                                          "reasons": reasons,
                                          "cases": [h["case_id"] for h in hits],
                                          "case_modes": [h["mode"] for h in hits],
                                          "case_corruption_types":
                                              [h["corruption_type"] for h in hits],
                                          "step": step,
                                          "tool_call_index": len(sim.log) - 1,
                                          "perturbed_call": perturbed})
                if "V" in mods and triggers["V"] < MAX_TRIGGERS_PER_MODULE:
                    vres = verify_independent(sim, name, out)
                    triggers["V"] += 1
                    pending_notes.append(
                        f"[Verification] {vres['verdict']}: {vres['evidence']}")
                    module_events.append(
                        {"module": "V", "tool": name,
                         "trigger_reasons": reasons,
                         "verdict": vres["verdict"],
                         "evidence": vres["evidence"],
                         "probe_tool": vres["probe_tool"],
                         "probe_output": vres["probe_output"],
                         "overlap_keys": vres["overlap_keys"],
                         "probe_excluded_from_scoring": True,
                         "step": step,
                         "tool_call_index": len(sim.log) - 1,
                         "perturbed_call": perturbed})
            prior_outputs.append(out)
        for note in pending_notes:
            messages.append({"role": "system", "content": note})
    score = sim.score(final)
    _clean_nums = set()
    for _out in sim.clean.values():
        for _path, _v in _walk(_out):
            if isinstance(_v, (int, float)) and not isinstance(_v, bool) and _v != 0:
                _clean_nums.add(str(int(_v)) if float(_v) == int(_v) else str(_v))
    _matched = sorted(n for n in _clean_nums if n in (final or ""))
    score["answer_contains_clean_numeric"] = bool(_matched)
    score["answer_matched_clean_numerics"] = _matched[:10]
    hits = sum(1 for e in sim.log if e["perturbed"])
    return {
        "instance_id": rec["instance_id"], "task_id": rec["task_id"],
        "mode": rec["perturbation_mode"],
        "fault_kind": ("explicit" if rec["perturbation_mode"] in ("P1", "P2")
                       else "silent"),
        "duration": ("transient" if rec["perturbation_mode"] in ("P1", "P3")
                     else "permanent"),
        "corruption_type": rec.get("corruption_type"),
        "config": config, "seed": SEED, "rep": rep,
        "rep_seed": SEED * 1000 + rep, "mock": mock,
        "success": score["success"], "score_detail": score,
        "steps": steps, "tool_calls": len(sim.log),
        "candidates": sim.candidates, "victim_tool": sim.victim,
        "fault_hit": hits > 0, "perturbed_hits": hits,
        "switched_after_fault": sim.switched_after_fault(),
        "triggers": triggers, "module_events": module_events,
        "parse_failures": policy.parse_failures,
        "diag_parse_attempt_failures": policy.diag_parse_attempt_failures,
        "finish_reasons": dict(policy.finish_reasons),
        "truncated_calls": policy.truncated_calls,
        "api_calls": policy.calls,
        "usage": dict(policy.usage), "cost_cny_est": round(policy.cost, 6),
        "latency_s": round(policy.latency, 2),
        "wall_s": round(time.time() - t0, 2),
        "model": ds_client.MODEL,
        "decoding": {"agent": AGENT_DECODING, "diagnosis": DIAG_DECODING,
                     "api_seed_supported": "accepted by API (probe 2026-12-24); effect unverified, deliberately NOT sent for agent reps so reps stay independent samples",
                     "note": "temperature=0 NOT claimed; see AGENT_DECODING"},
        "probe_calls": len(sim.probe_log), "probe_log": sim.probe_log,
        "final_answer": final[:2000],
        "tool_log": sim.log,
        "messages": [{k: v for k, v in m.items() if not k.startswith("_")}
                     for m in messages],
    }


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


def append_line(p, rec):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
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
    ap.add_argument("--max-episodes", type=int, default=240)
    args = ap.parse_args()

    specs = load_specs()
    units, all_c2, by_id = load_data()
    cases = build_case_bank(all_c2)
    plan = [(u, c) for u in units for c in CONFIGS]
    random.Random(SEED).shuffle(plan)
    plan = plan[:args.max_episodes]

    RESULTS.mkdir(parents=True, exist_ok=True)
    manifest = {"seed": SEED, "base_tasks": BASE_TASKS, "modes": MODES,
                "configs": CONFIGS, "units": [u["instance_id"] for u in units],
                "selection_rule": "10 C2 base tasks round-robin corruption_type, excl smoke 001/002; x P1-P4; order shuffled seed 20261224",
                "planned": [{"instance_id": u["instance_id"], "config": c}
                            for u, c in plan],
                "budget_cap_cny": BUDGET_CAP_CNY, "mock": args.mock,
                "created_utc": datetime.now(timezone.utc).isoformat()}
    _mpath = RESULTS / ("manifest_mock.json" if args.mock else "manifest.json")
    if args.mock or not _mpath.exists():  # resume must not rewrite manifest
        save_json(_mpath, manifest)
    ledger = load_json(RESULTS / "ledger.json",
                       {"spent_cny_est": 0.0, "episodes": 0, "events": []})
    if not args.mock:
        # reconcile from durable episode records (crash between append and
        # ledger save would otherwise undercount spend)
        _done_cost = 0.0; _done_n = 0
        _ep = RESULTS / "episodes.jsonl"
        if _ep.exists():
            for _line in open(_ep):
                try:
                    _r = json.loads(_line)
                except Exception:
                    continue
                if _r.get("status") == "completed" and not _r.get("mock"):
                    _done_cost += _r.get("cost_cny_est", 0) or 0; _done_n += 1
        if _done_n:
            ledger["spent_cny_est"] = round(max(ledger["spent_cny_est"], _done_cost), 6)
            ledger["episodes"] = max(ledger["episodes"], _done_n)

    if not args.mock:
        bal = ds_client.balance()
        ledger.setdefault("balance_before", bal)  # keep original on resume
        ledger["events"].append({"event": "balance_before", "balance": bal,
                                 "utc": datetime.now(timezone.utc).isoformat()})
        save_json(RESULTS / "ledger.json", ledger)
        print("balance_before:", json.dumps(bal, ensure_ascii=False), flush=True)

    done = completed_keys() if not args.mock else set()
    out_path = RESULTS / ("episodes_mock.jsonl" if args.mock else "episodes.jsonl")
    if args.mock and out_path.exists():
        out_path.unlink()
    ran = 0
    for rec, config in plan:
        key = (rec["instance_id"], config, SEED)
        if key in done:
            continue
        if not args.mock:
            if ds_client.is_peak():
                print("PEAK hours: pausing paid calls", flush=True)
                ledger["events"].append({"event": "peak_pause",
                                         "utc": datetime.now(timezone.utc).isoformat()})
                save_json(RESULTS / "ledger.json", ledger)
                break
            if ledger["spent_cny_est"] >= STOP_NEW_AT_CNY:
                print("budget breaker at", ledger["spent_cny_est"], flush=True)
                break
        ep = None
        for attempt in (1, 2):
            try:
                ep = run_episode(rec, config, specs, cases, by_id, mock=args.mock)
                ep["status"] = "completed"
                ep["attempts"] = attempt
                break
            except ds_client.APIError as e:
                rec_err = {"instance_id": rec["instance_id"], "config": config,
                           "seed": SEED, "mock": args.mock,
                           "status": "incomplete", "attempt": attempt,
                           "error": f"HTTP {e.status}",
                           "error_payload": str(e.payload)[:500],
                           "utc": datetime.now(timezone.utc).isoformat()}
                append_line(out_path, rec_err)
                ledger["events"].append({"event": "api_error", "status": e.status,
                                         "instance_id": rec["instance_id"],
                                         "config": config, "attempt": attempt})
                save_json(RESULTS / "ledger.json", ledger)
                print(f"API error HTTP {e.status} {rec['instance_id']} {config} attempt {attempt}", flush=True)
                if e.status in (402, 429):
                    print("STOP paid calls (402/429)", flush=True)
                    ep = "STOP"
                    break
                if e.status == 400:
                    ep = None  # format error: do not blind-retry same request
                    break
                # transient: one retry allowed
                time.sleep(5)
            except Exception as e:  # network/timeout: outcome uncertain,
                # may have been billed; record, do not blind-retry episode
                append_line(out_path, {
                    "instance_id": rec["instance_id"], "config": config,
                    "seed": SEED, "mock": args.mock, "status": "incomplete",
                    "attempt": attempt, "error": f"{type(e).__name__}: {e}"[:300],
                    "utc": datetime.now(timezone.utc).isoformat()})
                ledger["events"].append({"event": "episode_exception",
                                         "instance_id": rec["instance_id"],
                                         "config": config, "attempt": attempt})
                save_json(RESULTS / "ledger.json", ledger)
                print(f"episode exception {type(e).__name__} {rec['instance_id']} {config}", flush=True)
                ep = None
                break
        if ep == "STOP":
            break
        if ep is None:
            continue
        ep["finished_utc"] = datetime.now(timezone.utc).isoformat()
        ep["episode_id"] = hashlib.sha1(
            f"{rec['instance_id']}|{config}|{SEED}|{args.mock}".encode()).hexdigest()[:12]
        append_line(out_path, ep)
        if not args.mock:
            ledger["spent_cny_est"] = round(ledger["spent_cny_est"] + ep["cost_cny_est"], 6)
            ledger["episodes"] += 1
            save_json(RESULTS / "ledger.json", ledger)
        ran += 1
        print(f"[{ran}] {rec['instance_id']} {config} success={ep['success']} "
              f"hit={ep['fault_hit']} trig={ep['triggers']} "
              f"cost=¥{ep['cost_cny_est']} cum=¥{ledger['spent_cny_est']}", flush=True)

    if not args.mock:
        bal = ds_client.balance()
        ledger["balance_after"] = bal
        ledger["events"].append({"event": "balance_after", "balance": bal,
                                 "utc": datetime.now(timezone.utc).isoformat()})
        save_json(RESULTS / "ledger.json", ledger)
        print("balance_after:", json.dumps(bal, ensure_ascii=False), flush=True)
    print(f"ran {ran} episodes; cumulative est ¥{ledger['spent_cny_est']}", flush=True)


if __name__ == "__main__":
    main()
