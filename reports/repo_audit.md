# Repository / Data Audit: ToolMaze & ToolBench-X

Date: 2026-12-24. Zero-cost audit only: no paid API calls, no API keys written anywhere,
nothing installed.

## Method and hard limitation

Both repos were shallow-cloned into `~/workspace/agent_error_recovery/repos/`. The clone
command's output then failed an execution-risk check, so from that point this audit used
**plain text reading only**: no repo code was run, imported, installed, or unpacked, and no
further git commands were run inside the clones. Dataset archives were **not** downloaded
or extracted. Anything that would require executing code or opening the data files is
marked **unverified** below. Commit hashes/dates are from the clone output itself.

VM at audit time: Python 3.12.3, ~190 MB free RAM (298 MB available) — frugal handling
was necessary regardless.

## 1. Repositories

| Benchmark | Official repo (from paper/README) | Paper | Cloned commit |
|---|---|---|---|
| ToolMaze | https://github.com/Zhudongsheng75/ToolMaze | arXiv:2606.05806 | `e44d77e71ddce85fd110e782582dbb6998b8c4e2` (2026-12-07, "Add download_data.py and update README") |
| ToolBench-X | https://github.com/Foreverskyou/ToolBench-X | arXiv:2606.25819 | `125c30611fbdf85d6e7bf5b4a22dceb5fa8da58d` (2026-09-22, "Remove ToolBench-X license details from README") |

Clone sizes on disk: ToolMaze 2.4 MB, ToolBench-X 2.6 MB (code only; neither repo
contains its dataset).

## 2. ToolMaze

### Licence
- **Code: no licence found.** No `LICENSE` file in the repo root, and no licence section
  in `README.md` or `evaluation/README.md` (both read in full). So the code carries no
  explicit grant — reuse/redistribution rights are **unverified / not granted on paper**.
  This matters if we copy sandbox/judge/plugin code into our own harness rather than
  merely running it for research.
- **Dataset: Apache License 2.0.** HF dataset card (`dongsheng/ToolMaze`) states
  "This dataset is released under the Apache License 2.0" (news entry dated 2026-12-07).

### Data availability
- Not in the GitHub repo. Hosted on Hugging Face as `dongsheng/ToolMaze`, stored as
  Parquet; `download_data.py` (repo root) rebuilds per-task JSONs into
  `data/{perturbed_tasks,tasks,templates}/{c1..c4}/` via `huggingface_hub.snapshot_download`
  + `pyarrow`. **Not run in this audit** (execution-risk restriction + pyarrow weight).
- HF page is publicly browsable in the Dataset Viewer with no gated/login notice visible
  (page fetched 2026-12-24). Row counts from the card/viewer:
  `perturbed_tasks` 2,000 (500 per split c1–c4; this is the evaluated subset),
  `tasks` 400, `templates` 400. I.e. 400 base tasks (100 per complexity C1–C4) ×
  5 perturbation modes P0–P4 = 2,000 instances.
- Actual download-without-login: **unverified** (not attempted), but nothing on the card
  suggests gating.

### Task record structure
From `download_data.py` `KEY_ORDER` and the HF card's field table. A `perturbed_tasks`
record (rebuilt JSON) has keys:

```
task_id, template_id, complexity, task_description, user_input, execution_trace,
expected_result, valid_paths, alternative_tools, domains, perturbation_mode,
perturbation_point, perturbation_target, corruption_type
```

(Parquet rows additionally carry `instance_id` and a flat `query` column; JSON-valued
fields are stored as JSON strings.) Example seen in the viewer: `C1_task_001_P3`,
`complexity=C1`, `perturbation_mode=P3`, `perturbation_point=2`,
`corruption_type=temporal_contradiction`, `domains=["Travel"]`, `user_input` =
`{"query": "Please first check the status of flight CA1234...", "check_in_date": ...}`
(truncated). `execution_trace` steps have keys
`step, tool_name, arguments, output, status, is_perturbed, error_message?, is_optional?`.
`expected_result` = `{"tool_calls": [{"tool_name", "arguments", "output", "status"}, ...]}`
(C1 only at top level; C2–C4 carry it per valid path). `valid_paths` elements:
`path_id, tools, node_sequence, group_choices, execution_trace, expected_result`
(C2/C3: 2 paths; C4: 4–8). `templates` records:
`template_id, complexity, task_goal, domains, dag, alternative_groups,
parameter_bindings, parameter_bindings_by_node, user_input_schema`.

### Fault taxonomy (P0–P4)
2×2 design (manifestation × duration) plus baseline, per HF card + `judge.py` docstring:

| Mode | Kind | Victim response |
|---|---|---|
| P0 | none | normal output (baseline) |
| P1 | explicit, transient | error (e.g. 503) on first call only; retry succeeds |
| P2 | explicit, permanent | error (e.g. 410) on every call |
| P3 | implicit/silent, transient | semantically corrupted but normal-looking output, first call only |
| P4 | implicit/silent, permanent | corrupted output on every call |

Explicit errors drawn from fixed pools (9 transient, 12 permanent). Implicit corruptions
were LLM-pre-generated under 9 `corruption_type`s: `physics_violation`,
`fact_contradiction`, `internal_contradiction`, `statistical_inconsistency`,
`temporal_contradiction`, `logic_violation`, `missing_required_fields`,
`irrelevant_response`, `tool_leakage`. Implicit steps have `status="success"` in the
trace — the silence is by construction. Complexity axis: C1 linear single path,
C2 1-to-N alternatives, C3 N-to-N multi-path, C4 integrated multi-branch.

### Tool definitions
270 tools. Definitions are YAML in `tools/definitions/{source,processor,action,alternatives}.yaml`;
each tool has `name, description, category, domain, substitutes, paradigms`, where
`paradigms.function_call.spec` is already an OpenAI-style function spec
(`name/description/parameters{type:object, properties, required}`) and `paradigms.mcp`
holds a prompt signature/description + output schema. `evaluation/agents/openai_agent.py`
wraps the spec as `{"type":"function","function":spec}` — i.e. **native OpenAI
function-calling schema, no conversion work needed**. Executable behaviour lives in
`tools/plugins/*.py` (one module per tool, `TOOL_NAME` + `execute(arguments, context)`),
loaded dynamically by `toolmaze/core/executor.py`, which also does argument
validation/coercion against the YAML schema and records history in an
`ExecutionContext`. Plugins can be stateful via context history (inventory/device state).

### Native scoring — deterministic, not LLM-judged (in practice)
`evaluation/core/judge.py` (`JudgeSystem`) is pure rule-based trace checking:
tool-name coverage/counts, retry detection, path completion, stop-after-victim rules,
and a keyword check for explicit abort text in the final answer (C1 P2/P4 when the
victim is the last node). The constructor accepts an `llm_client` and the runner builds
one from config, but **no judge code path calls it** in the version read — the LLM judge
is vestigial. Important weakness: success is judged on *which tools were called
successfully* (a call counts as successful iff its output dict has no `"error"` key),
**not** on argument correctness or final-answer/output equality with `expected_result`,
even though `expected_result` contains reference arguments and outputs. Metrics
(`evaluation/core/metrics.py`, per README): TSR, PRR (resolved perturbation hits / hits),
RC (recovery cost vs oracle suffix).

### Dependencies / runner / keys
- README prescribes conda **Python 3.10**; no `pyproject.toml`. `requirements.txt`:
  `openai>=1.0.0, anthropic>=0.18.0, pyyaml>=6.0, huggingface_hub>=0.23.0, pyarrow>=14.0.0`.
  pyarrow is the only heavy dep and is only needed for `download_data.py`.
- Entry points: `evaluation/scripts/run_eval.py` (single task/category/modes),
  `run_api_eval.py`, `run_batch_api_eval.py`.
- Keys: YAML config `evaluation/configs/openai_eval_config_c1.yaml` has `agent.api_key`
  and `judge.api_key` fields; `${VAR}` values are expanded from environment variables by
  `run_eval.py:load_config`, and the README's documented flow is `export OPENAI_API_KEY=...`
  with `api_key: "${OPENAI_API_KEY}"`. The shipped YAML has empty `api_key: ""` /
  `base_url: ""`. **No `.env` file is required**; keys can stay in env vars only.
  (Not complied with anything here — no keys were placed anywhere.)

## 3. ToolMaze minimal reimplementation harness

What a faithful reimplementation needs, component by component:

1. **Data loading**: read Parquet (or the rebuilt JSONs) for `perturbed_tasks` +
   `templates`; decode JSON-string columns. ~14 fields/instance (above).
2. **Tool set per task**: tools are *not* listed in the task record directly. The sandbox
   derives them from tool names appearing in `execution_trace` (C1) or the union over
   `valid_paths[].execution_trace` (C2–C4), then looks each up in the YAML definitions.
   A reimplementation must replicate this derivation or the agent sees a different tool set.
3. **Tool execution**: the 270 Python plugins + executor semantics (schema validation,
   number→string / string→number coercion, `{"error": ...}` outputs, history recording,
   and the `InferenceContext` wrapper that hides `user_input`/context data from plugins
   to prevent parameter leakage while preserving history). Reimplementing plugin behaviour
   from scratch is the biggest chunk; reusing the plugins is a code-licence question
   (see above — no licence found).
4. **Fault injection** (`evaluation/core/sandbox.py`, `ExecutionEngine._intercept_tool_call`
   / `_should_perturb`): the faulty response is **pre-generated and stored in the data**
   (the `is_perturbed` trace step's `output`/`status`); injection = intercept the call
   and return the stored output instead of executing the plugin.
   - C1: fixed victim from the trace's `is_perturbed` step.
   - C2/C3: *first-touch* — whichever alternative-group tool the agent calls first
     activates that path's perturbation map; other alternatives stay clean.
   - C4: per-slot first-touch — first-called tool in each slot becomes that slot's victim;
     a run can hit several faults.
   - P1/P3: perturb only the first call to the victim (call count from context history);
     P2/P4: perturb every call.
5. **Agent loop** (`openai_agent.py` + sandbox `run`): system prompt differs by mode —
   a plain prompt for P0 and a *fault-aware* prompt for P1–P4 (tells the model tools may
   fail, to check coherence, to abort explicitly). `parallel_tool_calls=False`, and if the
   model returns multiple tool calls only the first is kept. Transient API errors and
   empty responses are retried (up to 5, exponential backoff). `max_rounds` from config
   (shipped YAML: 25; sandbox default 15). Tool results returned as `role:"tool"` JSON.
6. **Judge**: replicate `judge.py` exactly, including its quirks: success = no `"error"`
   key in output; C1 P1/P3 require retry-then-success + all required tools; C1 P2/P4
   require pre-victim tools done, victim called, no non-victim tool after first victim
   call, plus abort keywords in final answer if victim is last node; C2 transient passes
   on retry *or* switch; C2 permanent requires switch; C3/C4 require completing a full
   valid path (retry path or switched path). Templates are loaded by the judge for
   dependency analysis in a helper (`_check_p2_p4_trace_dependency_aware`) that the main
   C1 dispatch does not appear to call — **unverified** whether any path uses it.
7. **Metrics**: TSR/PRR/RC definitions above; PRR/RC need per-call `perturbation_status`
   logging and the oracle recovery-cost computation from task structure.

**Expected results for deterministic checking: yes.** `expected_result.tool_calls`
(reference tool names, arguments, outputs) exists for C1 and per valid path for C2–C4,
so a stricter deterministic checker (argument/output match) is possible — but that would
*deviate* from native scoring, which ignores arguments and final-answer content.

**Deviation risks if we reimplement instead of running their runner:**
- System-prompt wording (esp. fault-aware P1–P4 prompt and abort phrasing the judge's
  keyword list expects) — small changes move P2/P4 pass rates directly.
- First-touch victim selection (C2–C4) and transient call-counting via history —
  easy to get subtly wrong (e.g. counting failed validation calls).
- Plugin state/history semantics and argument coercion/validation errors, which create
  *incidental* explicit errors the judge counts as unsuccessful calls.
- Single-tool-call truncation and `parallel_tool_calls=False`.
- Judge quirks above (error-key success test; abort keywords; retry-or-switch rules).
- Config defaults: temperature 1, max_tokens 16000, max_rounds 25 in shipped YAML.
- Code licence: reimplementing *behaviour* from reading is safer than copying code,
  given no licence grant was found. (Not legal advice; flag for the parent/user.)

### Task IDs and deterministic explicit-vs-silent stratification
- `instance_id = {task_id}_{mode}`, `task_id = C{1..4}_task_{001..100}` (zero-padded),
  mode `P0..P4`. The five instances of a base task share `task_id`.
- **Yes, deterministic stratification is trivial**: explicit = P1/P2, silent = P3/P4,
  baseline = P0, read straight off the ID suffix / `perturbation_mode` field.
  Lexicographic sort of instance IDs = numeric order within each complexity (zero
  padding), so e.g. "first N sorted task_ids per (C, P) cell" is a reproducible sample,
  and the same base tasks can be paired across P1–P4 (within-task explicit-vs-silent
  contrast). Caveat: in C1, P2/P4 "pass" means graceful abort, not task completion, so
  C1 permanent-mode TSR is not commensurate with C2–C4 completion; and P3/P4 differ by
  `corruption_type` (9 types) which is a further stratification variable in the data.

## 4. ToolBench-X

### Licence — code and dataset differ sharply
- **Code: MIT** (`LICENSE`, "Copyright (c) 2026 ToolBench-X Team", standard MIT text).
- **Dataset: restrictive, verified exact text** from the HF dataset card
  (`Foreverskyou/ToolBench-X`, License section):
  > "ToolBench-X is only used for academic research. Commercial use in any form is
  > prohibited. Without prior approval, you cannot distribute, publish, copy,
  > disseminate, or modify ToolBench-X in whole or in part. You must strictly comply
  > with the above restrictions."
  This confirms the earlier sighting: academic-only, no redistribution, no modification
  without prior approval. Note the GitHub README's "Dataset" section is now empty and
  the HEAD commit message is "Remove ToolBench-X license details from README" — the
  restrictive terms currently live only on the HF card. Practical consequence: we may
  presumably *use* it for academic research, but cannot redistribute or publish modified
  versions (e.g. releasing our derived task subsets/trajectories containing their data
  would need approval). Flagged for the parent/user; not legal advice.

### Data availability
- Not in the GitHub repo (no `tasks/`, `tools/`, or `tools_exception/` directories in
  the clone). HF dataset repo contains three zips (file listing via search index,
  2026-12-24): `tasks.zip` 629 kB, `tools.zip` 4.42 MB, `tools_exception.zip` 26.5 MB
  (31.5 MB total). Dataset Viewer is unavailable ("heuristics could not detect any
  supported data files"); card metadata is empty/missing YAML.
- No gated/login notice was visible on the public card. Whether the zips download
  without login: **unverified** — not downloaded in this audit (execution-risk
  restriction on unpacking + restrictive licence; downloading for inspection was
  judged unnecessary to answer the audit questions).
- Claimed size: 1,106 tasks (378 sequential / 358 parallel / 370 mixture), 7 topics,
  84 subtopics, 4,956 tools (paper/card). Actual zip contents/row counts: **unverified**.

### Task record structure
From generation prompts + loader/evaluation code (actual data files unverified):
task JSON files under `tasks/{sequential,parallel,mixture}/{topic}/{subtopic}.json`,
each `{"tasks": [...]}` or a bare list/dict (`agent/loader.py:load_task`). A task record:

```json
{"id": "task_1", "user_prompt": "...", "tools_used": ["tool_a", "tool_b"],
 "final_answer": "..."}
```

(`tools_used` entries are objects `{"tool_name", "type": "sequential"|"parallel"}` for
mixture tasks.) Tools are per-task Python modules:
`tools/{task_type}/{topic}/{subtopic}/{task_id}.py` (baseline) and
`tools_exception/{task_type}/{category}/{topic}/{subtopic}/{task_id}.py` (hazard
version), dynamically imported by `agent/loader.py:load_tool_module`. Exception tools
embed `EXCEPTION_HINTS` dicts and an injection controller (see taxonomy). A hint catalog
`tools_exception/exception_hints_catalog.json` is referenced by the runner.

### Fault taxonomy (5 hazard types)
Specification Drift, Invocation Error, Execution Failure, Output Drift,
Cross-source Conflict (paper/card; generation prompt names them Specification /
Invocation / Execution / Output / Cross-Source *Uncertainty*, one category per task).
Injection is **in the tool code itself** (patched Python functions with
`maybe_inject(failpoint, payload, context)`, failpoints like `before_tool_logic`,
`before_return`; config via `INJECTION_CONFIG_JSON` env / `INJECT_<FAILPOINT>_*`
fallbacks; probability + `max_times` per failpoint; `FAIL_SEED` for determinism;
profiles `strict_no_hint_profile` vs `guided_with_hint_profile`). Supported exception
types: `TimeoutError, ConnectionError, ValueError, KeyError, OSError, RuntimeError`;
drift modes include field rename/type/shape/unit drift, dropped/coerced/truncated
fields, implicit defaults.
Explicit-vs-silent mapping (**inference from the generation prompt, unverified against
data**): Execution Failure = explicit (raised exceptions); Specification Drift, Output
Drift, Cross-source Conflict = silent/wrong-result; Invocation Error = mixed
(dropped/coerced/truncated arguments are silent, some surface as errors).

### Tool definitions
Tools are Python functions; `agent/parser.py:build_openai_tool_schema` converts them to
OpenAI function-calling schema via `langchain_core.utils.function_calling.convert_to_openai_tool`
(name overwritten with the benchmark tool name, `additionalProperties: False`).
So the agent-facing format is standard OpenAI tools, but the source of truth is
executable Python, not declarative schema.

### Native scoring — deterministic exact match
`agent/evaluation.py:compute_exact_match_metrics`: `str(final_answer).strip()` must
equal `str(expected_answer).strip()` exactly. No LLM judge in the scoring path read.
(Caveat: the *agent* pipeline itself, `agent/llm_client.py`, includes deterministic
scalar extraction plus an LLM fallback to synthesize the final scalar — that is part of
the evaluated system, not the scorer.) Every task has a canonical `final_answer`, so
deterministic checking is native here.

### Dependencies / runner / keys
- No Python version specified anywhere found (**unverified**; README just says
  `pip install -r requirements.txt`). `requirements.txt` (pinned):
  `openai==2.30.0, python-dotenv==1.1.1, tenacity==9.1.2, langchain-core==0.3.83,
  tqdm==4.67.3`. langchain-core is the heaviest; note the runner optionally imports
  `evalscope` (not in requirements) with a dict fallback.
- Entry point: `run_evalscope_local_runtime.py` (modes baseline/with_hint/oracle_label/
  ab/all; requires `--tasks-dir` and `--tools-dir`), plus `main_model_driven.py` /
  `ab_main_model_driven.py`. Data-generation scripts `gpt_gentask.py`,
  `gpt_gentool.py`, `gpt_genexception.py` are also in the repo.
- Keys: README instructs `cp config/.env.example config/.env` and editing in an API
  key; `config/settings.py` loads `config/.env` via python-dotenv, and
  `agent/llm_client.py` reads `OPENAI_API_KEY` / `OPENAI_BASE_URL` from the environment.
  **Blocker/inconsistency: `config/.env.example` does not exist in the cloned repo**
  (config/ contains only `settings.py`), so the documented setup step fails as-is.
  Per instructions, this was noted, not complied with — no `.env` was created and no key
  placed anywhere. Env-var-only operation appears possible since settings/llm_client
  read from `os.environ` after the optional dotenv load.

## 5. Blockers, risks, unverified items

1. **Execution-risk restriction**: after cloning, repo code could not be run/imported/
   unpacked in this audit. Hence unverified: actual dataset download (both), ToolBench-X
   zip contents and true row counts, whether ToolMaze `download_data.py` works on
   Python 3.12, runtime behaviour of both runners, and any claim needing execution.
   A follow-up with explicit user approval to process these repos would be needed to
   verify by running.
2. **ToolMaze code licence missing** (dataset Apache-2.0). Copying sandbox/judge/plugin
   code into our harness has no explicit grant; clean-room reimplementation or author
   permission are the safe options.
3. **ToolBench-X dataset licence restrictive** (academic only; no distribution/
   publication/copying/modification without prior approval), despite MIT code. Affects
   releasing derived data/trajectories; internal academic use appears intended.
4. **ToolBench-X setup broken as documented**: `config/.env.example` missing; dataset
   not in repo and README gives no download instructions (HF zips must be fetched and
   unpacked manually — layout inferred from loader code, unverified).
5. **ToolMaze native judge is weak**: tool-coverage only, ignores arguments and final
   answer; C1 P2/P4 pass = graceful abort. Any paper claim should state which scoring
   we use; stricter deterministic checking is possible from `expected_result`.
6. RAM on the VM is very tight (~0.2–0.3 GB free/available at probe); pyarrow /
   langchain-core installs and parallel runners (default max_workers 4–8) need care.
   Nothing was installed in this audit.

## 6. Bottom line for the pre-experiment

- **ToolMaze is the lower-friction primary benchmark**: public Apache-2.0 data
  (2,000 instances), explicit (P1/P2) vs silent (P3/P4) stratification directly from
  task IDs with paired base tasks, pre-generated stored faults (identical faults for
  every arm), OpenAI-schema tools, deterministic (if weak) native judge, env-var keys.
  Main risks: unlicensed code (reimplement, don't copy) and judge/prompt quirks that a
  reimplementation must replicate to stay comparable.
- **ToolBench-X is usable only with licence care**: MIT code and exact-match scoring are
  attractive, and its 5 hazard types complement ToolMaze, but the dataset terms bar
  redistribution/modification, data ships as opaque zips with no viewer, setup docs are
  incomplete, and faults live inside per-task Python tool code (harder to audit/stratify
  without opening the data — explicit-vs-silent mapping above is inference, unverified).
