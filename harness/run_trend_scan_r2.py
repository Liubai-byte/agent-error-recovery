#!/usr/bin/env python3
"""Trend scan r2 DeepInfra direct: 256 eps cap $0.50 breaker $0.45.
Prereg reports/trend_scan_r2_prereg.md. SENTRY frozen playbook."""
import hashlib,json,os,random,sys,threading,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent)); sys.path.insert(0,str(Path(__file__).parent/"strong_baseline"))
import di_client as or_client, run_stage2 as H, sentry as sb
from run_gate2 import GATE_TASKS,MODES
DECODING={"agent":{"thinking":"enabled via chat_template_kwargs","temperature":0.7,"top_p":0.95,"max_tokens":4096,"seed":None},
"diagnosis":{"thinking":"disabled via chat_template_kwargs","temperature":0,"response_format":"json_object","max_tokens":1024},
"platform":"deepinfra-direct","model":or_client.MODEL,"quantization":"unconfirmed-default",
"note":"prereg reports/trend_scan_r2_prereg.md"}
H.ds_client=or_client
ROOT=H.ROOT; RESULTS=ROOT/"results"/"trend_scan_r2"
CONFIGS=["Base","D","R","V","D+R","D+V","SENTRY","Oracle"]
SEED=20261229; CAP=0.50; BREAKER=0.47
LOCK=threading.Lock(); STOP=threading.Event()
STATE={"spent":0.0,"episodes":0,"ran":0}; LEDGER=None; PLAYBOOK=None

def append_locked(rec):
    with LOCK:
        with open(RESULTS/"episodes.jsonl","a") as f:
            f.write(json.dumps(rec,ensure_ascii=False,default=str)+"\n");f.flush();os.fsync(f.fileno())
def save_ledger():
    with LOCK:
        LEDGER["spent_usd"]=round(STATE["spent"],6);LEDGER["episodes"]=STATE["episodes"]
        H.save_json(RESULTS/"ledger.json",LEDGER)

def run_one(rec,config,specs,cases,by_id):
    if STOP.is_set(): return "skipped-stop"
    with LOCK:
        if STATE["spent"]>=BREAKER: STOP.set(); return "skipped-breaker"
    ep=None
    for attempt in (1,2):
        or_client.reset_call_log()
        try:
            if config=="SENTRY":
                ep=sb.run_episode_sentry(rec,config,specs,PLAYBOOK,by_id,
                    policy=H.FlashPolicy(),mock=False,admit_lessons=False)
            else:
                ep=H.run_episode(rec,config,specs,cases,by_id,mock=False)
            ep["status"]="completed";ep["attempts"]=attempt
            ep["calls_provenance"]=list(or_client.call_log());break
        except or_client.APIError as e:
            append_locked({"instance_id":rec["instance_id"],"config":config,"seed":SEED,
                "status":"incomplete","attempt":attempt,"error":f"HTTP {e.status}",
                "error_payload":str(e.payload)[:500],
                "calls_provenance":list(or_client.call_log()),
                "utc":datetime.now(timezone.utc).isoformat()})
            print(f"API {e.status} {rec['instance_id']} {config} att{attempt}",flush=True)
            if e.status in (402,429):
                STOP.set()
                with LOCK: LEDGER["events"].append({"event":"stop_402_429","status":e.status,"utc":datetime.now(timezone.utc).isoformat()})
                save_ledger();return "STOP"
            if e.status==400: return "incomplete-400"
            time.sleep(5)
        except Exception as e:
            append_locked({"instance_id":rec["instance_id"],"config":config,"seed":SEED,
                "status":"incomplete","attempt":attempt,"error":f"{type(e).__name__}: {e}"[:300],
                "calls_provenance":list(or_client.call_log()),
                "utc":datetime.now(timezone.utc).isoformat()})
            print(f"EXC {type(e).__name__} {rec['instance_id']} {config}: {e}",flush=True)
            return "incomplete-exc"
    ep["seed"]=SEED;ep["experiment"]="trend_scan_r2"
    ep["finished_utc"]=datetime.now(timezone.utc).isoformat()
    ep["episode_id"]=hashlib.sha1(f"{rec['instance_id']}|{config}|{SEED}".encode()).hexdigest()[:12]
    ep["cost_usd"]=round(ep["cost_cny_est"],6);ep["cost_cny_est"]=round(ep["cost_usd"]*7.3,6)
    ep["model"]=or_client.MODEL;ep["decoding"]=DECODING
    append_locked(ep)
    with LOCK:
        STATE["spent"]=round(STATE["spent"]+ep["cost_usd"],6);STATE["episodes"]+=1;STATE["ran"]+=1
        ran,cum=STATE["ran"],STATE["spent"]
    save_ledger()
    print(f"[{ran}] {rec['instance_id']} {config} ok={ep['success']} trig={ep['triggers']} cost=${ep['cost_usd']} cum=${cum}",flush=True)
    return "completed"

def main():
    global LEDGER,PLAYBOOK
    RESULTS.mkdir(parents=True,exist_ok=True)
    specs=H.load_specs();data=json.load(open(H.DATA));all_c2=data["c2"]
    by_id={r["instance_id"]:r for r in all_c2}
    units=[by_id[f"{t}_{m}"] for t in GATE_TASKS for m in MODES]
    cases=H.build_case_bank(all_c2,extra_excluded=GATE_TASKS)
    PLAYBOOK=sb.seed_playbook(all_c2,exclude_task_ids=set(GATE_TASKS))
    plan=[(u,c) for u in units for c in CONFIGS]
    random.Random(SEED).shuffle(plan)
    done=set();out=RESULTS/"episodes.jsonl";done_cost=0.0
    if out.exists():
        for line in open(out):
            try:r=json.loads(line)
            except Exception:continue
            if r.get("status")=="completed":
                done.add((r["instance_id"],r["config"],r["seed"]));done_cost+=r.get("cost_usd",0) or 0
    todo=[(u,c) for u,c in plan if (u["instance_id"],c,SEED) not in done]
    if not (RESULTS/"manifest.json").exists():
        H.save_json(RESULTS/"manifest.json",{"seed":SEED,"tasks":GATE_TASKS,"modes":MODES,
            "configs":CONFIGS,"units":[u["instance_id"] for u in units],"model":or_client.MODEL,
            "provider":or_client.PROVIDER,"decoding":DECODING,"cap_usd":CAP,"breaker_usd":BREAKER,
            "sentry":{"frozen_playbook":True,"playbook_seed_size":len(PLAYBOOK),"need_check":"rule"},
            "planned":[{"instance_id":u["instance_id"],"config":c} for u,c in plan],
            "created_utc":datetime.now(timezone.utc).isoformat()})
    LEDGER=H.load_json(RESULTS/"ledger.json",{"spent_usd":0.000044,"episodes":0,"smoke_usd":0.000044,"events":[{"event":"smoke_thinking_toggle","cost_usd":0.000044,"note":"off: no reasoning, JSON ok; on: reasoning_content present"}]})
    STATE["spent"]=round(max(LEDGER["spent_usd"],done_cost),6);STATE["episodes"]=max(LEDGER["episodes"],len(done))
    spend=or_client.key_spend()
    LEDGER["events"].append({"event":"start","workers":6,"completed_before":len(done),
        "playbook_seed_size":len(PLAYBOOK),"spend":spend,"utc":datetime.now(timezone.utc).isoformat()})
    save_ledger()
    print(f"plan 256 done {len(done)} todo {len(todo)} playbook {len(PLAYBOOK)} spent ${STATE['spent']}",flush=True)
    print("key_spend_before:",json.dumps(spend),flush=True)
    t0=time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        res=[f.result() for f in as_completed([ex.submit(run_one,u,c,specs,cases,by_id) for u,c in todo])]
    from collections import Counter
    print("outcomes:",dict(Counter(res)),flush=True)
    spend=or_client.key_spend()
    LEDGER["events"].append({"event":"key_spend_after","spend":spend,"utc":datetime.now(timezone.utc).isoformat()})
    LEDGER["wall_s"]=round(time.time()-t0,1);save_ledger()
    print("key_spend_after:",json.dumps(spend),flush=True)
    print(f"ran {STATE['ran']} cum ${STATE['spent']} wall {LEDGER['wall_s']}s",flush=True)
if __name__=="__main__":main()
