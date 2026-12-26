#!/usr/bin/env python3
"""Formal r1 DeepInfra: 6400 eps cap $14. Prereg reports/formal_r1_prereg.md.
Amendment 2026-12-25 (user approved resume): concurrency 6; per-call 429 backoff in di_client
at 334 eps; on 429 pause 60s and retry episode once; repeated 429 stops."""
import hashlib,json,os,random,sys,threading,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent)); sys.path.insert(0,str(Path(__file__).parent/"strong_baseline"))
import di_client as or_client, run_stage2 as H, sentry as sb
MODES=["P1","P2","P3","P4"]
DECODING={"agent":{"thinking":"enabled via chat_template_kwargs","temperature":0.7,"top_p":0.95,"max_tokens":4096,"seed":None},
"diagnosis":{"thinking":"disabled via chat_template_kwargs","temperature":0,"response_format":"json_object","max_tokens":1024},
"platform":"deepinfra-direct","model":or_client.MODEL,"quantization":"unconfirmed-default",
"note":"prereg reports/formal_r1_prereg.md"}
H.ds_client=or_client
ROOT=H.ROOT; RESULTS=ROOT/"results"/"formal_r1"
CONFIGS=["Base","D","R","V","D+R","D+V","SENTRY","Oracle"]
SEED=20261230; CAP=14.0; BREAKER=13.90; RESERVE=0.0035
LOCK=threading.Lock(); STOP=threading.Event()
STATE={"spent":0.0,"episodes":0,"ran":0,"inflight":0}; LEDGER=None; PLAYBOOK=None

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
        if STATE["spent"]+STATE["inflight"]*RESERVE>=BREAKER: STOP.set(); return "skipped-breaker"
        STATE["inflight"]+=1
    ep=None
    for attempt in (1,2):
        or_client.reset_call_log()
        try:
            if config=="SENTRY":
                ep=sb.run_episode_sentry(rec,config,specs,PLAYBOOK,by_id,
                    policy=H.FlashPolicy(),mock=False,admit_lessons=False)
            else:
                ep=H.run_episode(rec,config,specs,[c for c in cases if not c["case_id"].startswith(rec["task_id"]+"_")],by_id,mock=False)
            ep["status"]="completed";ep["attempts"]=attempt
            ep["calls_provenance"]=list(or_client.call_log());break
        except or_client.APIError as e:
            append_locked({"instance_id":rec["instance_id"],"config":config,"seed":SEED,
                "status":"incomplete","attempt":attempt,"error":f"HTTP {e.status}",
                "error_payload":str(e.payload)[:500],
                "calls_provenance":list(or_client.call_log()),
                "utc":datetime.now(timezone.utc).isoformat()})
            print(f"API {e.status} {rec['instance_id']} {config} att{attempt}",flush=True)
            if e.status==429 and attempt==1:
                with LOCK: LEDGER["events"].append({"event":"pause_429_60s","instance_id":rec["instance_id"],"config":config,"utc":datetime.now(timezone.utc).isoformat()})
                save_ledger(); print("429 pause 60s then retry once",flush=True); time.sleep(60); continue
            if e.status in (402,429):
                STOP.set()
                with LOCK: LEDGER["events"].append({"event":"stop_402_429","status":e.status,"utc":datetime.now(timezone.utc).isoformat()})
                save_ledger();STATE["inflight"]-=1; return "STOP"
            if e.status==400:
                with LOCK: STATE["inflight"]-=1
                return "incomplete-400"
            time.sleep(5)
        except Exception as e:
            append_locked({"instance_id":rec["instance_id"],"config":config,"seed":SEED,
                "status":"incomplete","attempt":attempt,"error":f"{type(e).__name__}: {e}"[:300],
                "calls_provenance":list(or_client.call_log()),
                "utc":datetime.now(timezone.utc).isoformat()})
            print(f"EXC {type(e).__name__} {rec['instance_id']} {config}: {e}",flush=True)
            with LOCK: STATE["inflight"]-=1
            return "incomplete-exc"
    with LOCK: STATE["inflight"]-=1
    ep["seed"]=SEED;ep["experiment"]="formal_r1"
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
    specs=H.load_specs()
    all_r=json.load(open(H.DATA))["c2"]+json.load(open(ROOT/"data"/"perturbed_c3.json"))["c3"]
    by_id={r["instance_id"]:r for r in all_r}
    tasks=sorted({r["task_id"] for r in all_r})
    units=[by_id[f"{t}_{m}"] for t in tasks for m in MODES]
    cases=H.build_case_bank(all_r)
    PLAYBOOK=sb.seed_playbook(all_r,exclude_task_ids=set())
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
        H.save_json(RESULTS/"manifest.json",{"seed":SEED,"tasks":tasks,"modes":MODES,
            "configs":CONFIGS,"units":[u["instance_id"] for u in units],"model":or_client.MODEL,
            "provider":or_client.PROVIDER,"decoding":DECODING,"cap_usd":CAP,"breaker_usd":BREAKER,
            "sentry":{"frozen_playbook":True,"playbook_seed_size":len(PLAYBOOK),"need_check":"rule"},
            "planned":[{"instance_id":u["instance_id"],"config":c} for u,c in plan],
            "created_utc":datetime.now(timezone.utc).isoformat()})
    LEDGER=H.load_json(RESULTS/"ledger.json",{"spent_usd":0.0,"episodes":0,"smoke_usd":0.0,"events":[]})
    STATE["spent"]=round(max(LEDGER["spent_usd"],done_cost),6);STATE["episodes"]=max(LEDGER["episodes"],len(done))
    spend=or_client.key_spend()
    LEDGER["events"].append({"event":"start","workers":16,"completed_before":len(done),
        "playbook_seed_size":len(PLAYBOOK),"spend":spend,"utc":datetime.now(timezone.utc).isoformat()})
    save_ledger()
    print(f"plan {len(plan)} done {len(done)} todo {len(todo)} playbook {len(PLAYBOOK)} spent ${STATE['spent']}",flush=True)
    print("key_spend_before:",json.dumps(spend),flush=True)
    t0=time.time()
    with ThreadPoolExecutor(max_workers=16) as ex:
        res=[f.result() for f in as_completed([ex.submit(run_one,u,c,specs,cases,by_id) for u,c in todo])]
    from collections import Counter
    print("outcomes:",dict(Counter(res)),flush=True)
    spend=or_client.key_spend()
    LEDGER["events"].append({"event":"key_spend_after","spend":spend,"utc":datetime.now(timezone.utc).isoformat()})
    LEDGER["wall_s"]=round(time.time()-t0,1);save_ledger()
    print("key_spend_after:",json.dumps(spend),flush=True)
    print(f"ran {STATE['ran']} cum ${STATE['spent']} wall {LEDGER['wall_s']}s",flush=True)
if __name__=="__main__":main()
