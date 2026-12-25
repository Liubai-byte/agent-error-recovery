"""DeepSeek Flash-only client via connector surrogate. No keys in files/env."""
import json, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.deepseek.com"
HOSTS = ["api.deepseek.com"]
MODEL = "deepseek-flash"  # user instruction: flash only, never pro

# USD per token, off-peak (public pricing 2026-12-24); peak = 2x.
PRICE = {"miss": 0.15e-6, "hit": 0.003e-6, "out": 0.60e-6}
USD_CNY = 7.3  # conservative estimate; reconciled against balance delta


def is_peak(now=None):
    now = now or datetime.now(timezone.utc)
    if now.weekday() >= 5:
        return False
    return now.hour in (1, 2, 3, 6, 7, 8, 9)  # 01-04, 06-10 UTC


def cost_cny(usage, peak=None):
    if not usage:
        return 0.0
    peak = is_peak() if peak is None else peak
    mult = 2.0 if peak else 1.0
    hit = usage.get("prompt_cache_hit_tokens", 0) or 0
    miss = usage.get("prompt_cache_miss_tokens")
    if miss is None:
        miss = max((usage.get("prompt_tokens", 0) or 0) - hit, 0)
    out = usage.get("completion_tokens", 0) or 0
    usd = (miss * PRICE["miss"] + hit * PRICE["hit"] + out * PRICE["out"]) * mult
    return usd * USD_CNY


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


class APIError(Exception):
    def __init__(self, status, payload):
        self.status, self.payload = status, payload
        super().__init__(f"HTTP {status}: {json.dumps(payload)[:300]}")


def chat(messages, tools=None, temperature=None, max_tokens=1024, timeout=120,
         response_format=None, thinking=None, reasoning_effort=None,
         top_p=None, seed=None):
    """Flash-only chat. Decoding truth (official DeepSeek docs checked
    2026-12-24, api-docs.deepseek.com/api/create-response/ + thinking-mode
    guide): temperature has NO effect in thinking mode; top_p for
    deepseek-flash in thinking mode defaults 1.0 and values <0.95 are
    treated as 0.95 (effective window 0.95-1.0); in non-thinking mode
    top_p is fixed 1.0 and ignored, temperature is the operative knob.
    So temperature=0 with thinking on was fictitious. Callers must pass
    explicit regime params and record requested vs effective values;
    temperature=None omits the field instead of sending a fake pin."""
    if MODEL != "deepseek-flash":
        raise RuntimeError("flash only")
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens}
    if temperature is not None:
        body["temperature"] = temperature
    if top_p is not None:
        body["top_p"] = top_p
    if seed is not None:
        body["seed"] = seed
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if response_format is not None:
        body["response_format"] = response_format
    if thinking is not None:
        body["thinking"] = thinking
    if reasoning_effort is not None:
        body["reasoning_effort"] = reasoning_effort
    req = urllib.request.Request(BASE + "/chat/completions",
                                 data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    add_surrogate_to_request(req, "custom.deepseek", allowed_hosts=HOSTS)
    t0 = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as resp:
            payload = read_json_response(resp)
            status = resp.status
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode(errors="replace"))
        except Exception:
            payload = {"error": "unparseable"}
        raise APIError(e.code, payload)
    latency = time.time() - t0
    usage = payload.get("usage", {}) or {}
    choice = (payload.get("choices") or [{}])[0]
    return {"status": status, "response": payload, "usage": usage,
            "cost_cny": cost_cny(usage), "latency_s": latency,
            "peak": is_peak(),
            "finish_reason": choice.get("finish_reason"),
            "model_returned": payload.get("model")}


def balance():
    req = urllib.request.Request(BASE + "/user/balance", method="GET")
    add_surrogate_to_request(req, "custom.deepseek", allowed_hosts=HOSTS)
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
        return read_json_response(resp)
