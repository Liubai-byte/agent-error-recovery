"""OpenRouter client for Gate 2: qwen/qwen3.5-9b pinned to DeepInfra bf16.
Same interface as ds_client.chat so run_stage2.FlashPolicy can be reused
unchanged via monkeypatch (H.ds_client = or_client). No keys in files/env;
credential via connector surrogate. Prereg: reports/gate2_qwen35_9b_prereg.md
"""
import json, sys, threading, time, urllib.request, urllib.error
from datetime import datetime, timezone

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://openrouter.ai/api/v1"
HOSTS = ["openrouter.ai"]
MODEL = "qwen/qwen3.5-9b"
PROVIDER = {"order": ["deepinfra"], "allow_fallbacks": False,
            "quantizations": ["bf16"]}
# Catalog price USD/token 2026-12-25 (fallback estimate only; response
# usage.cost preferred). DeepInfra bf16 endpoint list price may differ.
PRICE = {"prompt": 0.085e-6, "completion": 0.125e-6}
_tls = threading.local()
def call_log():
    if not hasattr(_tls, "log"):
        _tls.log = []
    return _tls.log
def reset_call_log():
    _tls.log = []
    return _tls.log


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


class APIError(Exception):
    def __init__(self, status, payload):
        self.status, self.payload = status, payload
        super().__init__(f"HTTP {status}: {json.dumps(payload)[:300]}")


def _post(body, timeout=180):
    req = urllib.request.Request(BASE + "/chat/completions",
                                 data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    add_surrogate_to_request(req, "custom.openrouter", allowed_hosts=HOSTS)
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
    return status, payload, time.time() - t0


def chat(messages, tools=None, temperature=None, max_tokens=1024, timeout=180,
         response_format=None, thinking=None, reasoning_effort=None,
         top_p=None, seed=None):
    """Translate FlashPolicy regimes: thinking enabled -> reasoning enabled
    + temperature 0.7/top_p 0.95 (prereg); thinking disabled -> reasoning
    disabled + caller temperature (0 for diagnosis)."""
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens,
            "provider": PROVIDER, "usage": {"include": True}}
    thinking_on = bool(thinking and thinking.get("type") == "enabled")
    body["reasoning"] = {"enabled": thinking_on}
    if thinking_on:
        body["temperature"] = 0.7
        body["top_p"] = 0.95
    else:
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
    status, payload, latency = _post(body, timeout=timeout)
    if isinstance(payload, dict) and payload.get("error") and not payload.get("choices"):
        err = payload["error"]
        code = err.get("code") if isinstance(err, dict) else None
        raise APIError(int(code) if str(code).isdigit() else 502, payload)
    usage = payload.get("usage", {}) or {}
    choice = (payload.get("choices") or [{}])[0]
    cost_usd = usage.get("cost")
    cost_estimated = False
    if cost_usd is None:
        cost_usd = ((usage.get("prompt_tokens", 0) or 0) * PRICE["prompt"]
                    + (usage.get("completion_tokens", 0) or 0) * PRICE["completion"])
        cost_estimated = True
    rec = {"utc": datetime.now(timezone.utc).isoformat(),
           "model_requested": MODEL, "model_returned": payload.get("model"),
           "provider_returned": payload.get("provider"),
           "system_fingerprint": payload.get("system_fingerprint"),
           "quantization_pinned": "bf16",
           "finish_reason": choice.get("finish_reason"),
           "usage": usage, "cost_usd": cost_usd,
           "cost_estimated": cost_estimated, "latency_s": round(latency, 2),
           "thinking_on": thinking_on}
    call_log().append(rec)
    return {"status": status, "response": payload, "usage": usage,
            "cost_cny": cost_usd,  # USD value; runner renames to cost_usd
            "cost_usd": cost_usd, "latency_s": latency, "peak": False,
            "finish_reason": choice.get("finish_reason"),
            "model_returned": payload.get("model")}


def key_spend():
    req = urllib.request.Request(BASE + "/key", method="GET")
    add_surrogate_to_request(req, "custom.openrouter", allowed_hosts=HOSTS)
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
        d = read_json_response(resp)
    data = d.get("data", {}) if isinstance(d, dict) else {}
    budgets = [{"scope": b.get("scope"), "limit_usd": b.get("limit_usd"),
                "spend_usd": b.get("spend_usd"),
                "remaining_usd": b.get("remaining_usd"),
                "resets_at": b.get("resets_at")}
               for b in data.get("budgets", [])]
    return {"usage_total": data.get("usage"), "budgets": budgets}
