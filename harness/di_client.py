"""DeepInfra direct client: Qwen/Qwen3.5-9B, same interface as or_client
so run_stage2.FlashPolicy reuses unchanged (H.ds_client = di_client).
Credential via connector surrogate custom.deepinfra, host api.deepinfra.com.
Prereg: reports/trend_scan_r2_prereg.md

Thinking control: DeepInfra/Qwen chat_template_kwargs enable_thinking.
Verified by smoke in trend_scan_r2 ledger (see report)."""
import json, random, sys, threading, time, urllib.request, urllib.error
from datetime import datetime, timezone

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.deepinfra.com/v1/openai"
HOSTS = ["api.deepinfra.com"]
MODEL = "Qwen/Qwen3.5-9B"
PROVIDER = {"order": ["deepinfra-direct"], "allow_fallbacks": False,
            "quantizations": ["unconfirmed-default"]}
# DeepInfra list price USD/token (fallback only; usage.estimated_cost preferred)
PRICE = {"prompt": 0.10e-6, "completion": 0.15e-6}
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


_429 = {"count": 0, "first": None}
_429_LOCK = threading.Lock()
def _post(body, timeout=180):
    """429 = model busy/autoscaling (DeepInfra docs: retry after short
    delay; not billed). Exponential backoff+jitter, up to 5 retries;
    give up only if 429 persists >10 min continuously."""
    t0 = time.time(); retries = 0
    while True:
        req = urllib.request.Request(BASE + "/chat/completions",
                                     data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        add_surrogate_to_request(req, "custom.deepinfra", allowed_hosts=HOSTS)
        try:
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as resp:
                payload = read_json_response(resp); status = resp.status
            with _429_LOCK: _429["first"] = None
            return status, payload, time.time() - t0, retries
        except urllib.error.HTTPError as e:
            try: payload = json.loads(e.read().decode(errors="replace"))
            except Exception: payload = {"error": "unparseable"}
            if e.code != 429: raise APIError(e.code, payload)
            retries += 1
            with _429_LOCK:
                _429["count"] += 1
                if _429["first"] is None: _429["first"] = time.time()
                first, total = _429["first"], _429["count"]
            print(f"429 backoff retry {retries} (total {total})", flush=True)
            if retries > 5 and time.time() - first > 600:
                raise APIError(429, payload)
            if retries > 5: retries = 5  # keep waiting until 10-min rule
            time.sleep(min(60, 2 ** retries) + random.uniform(0, 2))


def chat(messages, tools=None, temperature=None, max_tokens=1024, timeout=180,
         response_format=None, thinking=None, reasoning_effort=None,
         top_p=None, seed=None):
    """Match or_client decoding: thinking on -> temp 0.7/top_p 0.95;
    thinking off -> caller temperature (0 diagnosis)."""
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens}
    thinking_on = bool(thinking and thinking.get("type") == "enabled")
    body["chat_template_kwargs"] = {"enable_thinking": thinking_on}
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
    status, payload, latency, retries_429 = _post(body, timeout=timeout)
    if isinstance(payload, dict) and payload.get("error") and not payload.get("choices"):
        err = payload["error"]
        code = err.get("code") if isinstance(err, dict) else None
        raise APIError(int(code) if str(code).isdigit() else 502, payload)
    usage = payload.get("usage", {}) or {}
    choice = (payload.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    cost_usd = usage.get("estimated_cost")
    cost_estimated = False
    if cost_usd is None:
        cost_usd = ((usage.get("prompt_tokens", 0) or 0) * PRICE["prompt"]
                    + (usage.get("completion_tokens", 0) or 0) * PRICE["completion"])
        cost_estimated = True
    rec = {"utc": datetime.now(timezone.utc).isoformat(),
           "model_requested": MODEL, "model_returned": payload.get("model"),
           "provider_returned": "deepinfra-direct",
           "system_fingerprint": payload.get("system_fingerprint"),
           "quantization_pinned": "unconfirmed-default",
           "finish_reason": choice.get("finish_reason"),
           "has_reasoning_content": bool(msg.get("reasoning_content")),
           "usage": usage, "cost_usd": cost_usd,
           "cost_estimated": cost_estimated, "latency_s": round(latency, 2),
           "thinking_on": thinking_on, "retries_429": retries_429}
    call_log().append(rec)
    return {"status": status, "response": payload, "usage": usage,
            "cost_cny": cost_usd,  # USD value; runner renames to cost_usd
            "cost_usd": cost_usd, "latency_s": latency, "peak": False,
            "finish_reason": choice.get("finish_reason"),
            "model_returned": payload.get("model")}


def key_spend():
    """DeepInfra has no key-spend endpoint in this client; ledger is source."""
    return {"usage_total": None, "note": "deepinfra-direct; ledger only"}
