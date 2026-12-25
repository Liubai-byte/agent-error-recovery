"""Extract ToolMaze perturbed_tasks parquet -> JSON records (run sandboxed)."""
import json, sys
import pyarrow.parquet as pq

JSON_COLS = {"user_input", "execution_trace", "expected_result", "valid_paths",
             "perturbation_target", "alternative_tools"}
out = {}
for split in ["c1", "c2"]:
    rows = pq.read_table(f"data/perturbed_{split}.parquet").to_pylist()
    recs = []
    for r in rows:
        rec = {}
        for k, v in r.items():
            if v is None:
                continue
            if k in JSON_COLS and isinstance(v, str):
                try:
                    v = json.loads(v)
                except Exception:
                    pass
            rec[k] = v
        recs.append(rec)
    out[split] = recs
    print(split, len(recs), sorted(recs[0].keys()))
with open("data/perturbed_c1_c2.json", "w") as f:
    json.dump(out, f, ensure_ascii=False, default=str)
print("written")
