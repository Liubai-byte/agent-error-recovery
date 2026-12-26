import json,sys
import pyarrow.parquet as pq
JSON_COLS={"user_input","execution_trace","expected_result","valid_paths","perturbation_target","alternative_tools"}
rows=pq.read_table(sys.argv[1]).to_pylist(); recs=[]
for r in rows:
 rec={}
 for k,v in r.items():
  if v is None: continue
  if k in JSON_COLS and isinstance(v,str):
   try: v=json.loads(v)
   except Exception: pass
  rec[k]=v
 recs.append(rec)
json.dump({"c3":recs},open(sys.argv[2],"w"),ensure_ascii=False,default=str)
print(len(recs),sorted(recs[0].keys()))
