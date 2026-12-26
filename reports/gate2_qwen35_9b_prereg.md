# Gate 2 预注册：Qwen3.5-9B 降级操纵检验门检（2026-12-25，付费调用前写定）

用户批准（2026-12-25）："按这个设计跑门检，上限 $0.5"。ICML 标准。
背景：DeepSeek Flash 门检失败（Base 72%、Oracle 72%、提升 0pp，
`reports/manipulation_gate_report.md`），主因模型相对 ToolMaze C2 太强、
Base 自行换工具率 93%、无提升空间。本门检只换模型，其余尽量不变，
检验降级后信号是否出现。**门检结论只决定继续/停，不进论文当结果。**
D/R/V 为简化代理实现；强基线对照为后期承诺（见
`reports/decision_2026-12-25_model_downgrade_icml.md`），声称范围收窄为
信息通道层面。

## 假设
H_gate：换用 9B 级开源模型后，(a) Base 成功率落入有提升空间的区间，
(b) Oracle 相对 Base 拉开足够差距，(c) D 或 V 能吃到可观份额。
任一不成立 → 不进正式实验，先改题/改设计/停。

## 设计（与 Flash 门检配对可比）
- 同 8 道 C2 题：C2_task_034/016/036/028/012/015/010/020
  × P1–P4（显式/静默 × 暂时/永久）= 32 units，配对跨 7 配置
  Base/D/R/V/D+R/D+V/Oracle，1 rep = 224 集。顺序打乱 seed 20261227。
  同题理由：与 Flash 门检逐题配对，模型效应可直接对比。
- harness 与 Flash 门检完全相同（simulator、detector v2、D/R/V/Oracle
  注入方式、评分=路径完成、max 12 steps、每模块每集最多触发 2 次、
  R 案例库排除这 8 题防泄漏），仅模型后端 DeepSeek→OpenRouter。
- Oracle 定义不变：首次扰动输出后注入一条系统提示，点名坏工具与
  替代工具，不泄露干净值；仅作上限/操纵检验，永不作方法声称。

## 模型与解码（钉死，逐集记录）
- model slug 精确：`qwen/qwen3.5-9b`（无 :free/:batch 变体，无 auto）。
  目录价 $0.085/$0.125 per M（2026-12-25 实查），支持 tools/reasoning/
  response_format/temperature/top_p/seed。
- provider pinning：`provider.order=["deepinfra"]`、
  `allow_fallbacks=false`、`quantizations=["bf16"]`。endpoints API
  2026-12-25 实查：DeepInfra bf16 端点存在（权重版本名
  qwen3.5-9b-20260310），uptime 100%。逐集记录响应 model/provider/
  system_fingerprint（如有）/usage/cost/日期；量化以 pinning + 端点
  记录为准，响应不回量化时如实记为 pinned-bf16。
- Agent 解码：reasoning enabled（对应 Flash thinking on）、
  temperature=0.7、top_p=0.95、max_tokens=4096。
  max_tokens 与 Flash 门检一致（4096）以隔离模型效应，避免输出预算
  混杂（见 idea_output_budget_confound）；成本仍低，不构成压力。
  temperature 说明：Flash thinking 模式温度无效、实际 top_p 0.95；
  Qwen 经 OpenRouter 温度有效，取 0.7 为该模型常用采样值并记录。
  这是与 Flash 门检的已知差异，写入局限。seed 不发送，rep 为独立样本。
- 诊断解码：同模型，reasoning disabled、temperature=0、
  response_format json_object、max_tokens=1024、校验+1 次修复重试、
  失败注入干净通用提示（与 Flash 门检一致）。若 provider 不支持
  json_object 导致 400，冒烟阶段发现后改严格 prompt+解析并在此
  文档追加修订记录（付费全量前）。
- 成本记账：请求带 `usage.include=true` 取响应 cost（USD）；
  缺失时按目录价估算并标记 estimated。

## 指标与门检阈值（跑前定死）
主指标：路径完成成功率（与 Flash 门检同一评分）。
PASS 需同时满足：
(a) Base 成功率 ∈ [30%, 65%]（有空间但不至于全崩）；
(b) Oracle−Base ≥ +15pp（全体）或 ≥ +20pp（永久故障 P2/P4）；
(c) D 或 V 至少一个：吃掉 Oracle 提升的 ≥1/3（capture ratio，
    仅当 Oracle−Base>0 时定义）或相对 Base ≥ +10pp；
(d) 仪器：诊断解析失败率每层（显式/静默）≤5%；
    静默故障 detector 覆盖 ≥75%；V unknown ≤30%（V 触发中）。
次要/描述：显式/静默、暂时/永久分层成功率；Base 自行换工具率；
R−Base、(D+R)−D（描述性，D+V 等交互一律标 exploratory）；
故障命中率；截断率；单集成本/时长。
统计：配对差 + 按 8 道题 cluster bootstrap 95% CI（n 小，不做
显著性钓鱼；阈值判读以点估计为准、CI 报告不确定性）。

## 预算与停止规则
- 硬上限 $0.5（用户批准），breaker：累计实际成本 ≥$0.45 不再开新集。
  预估 224 集 × ~$0.0007 ≈ $0.16。另有 key 每日 $1 guardrail，
  跑前/跑后查 key-info spend 对账。
- 冒烟 ≤4 集（计入上限）：验 tool calling 格式、多轮 tool 消息、
  provider pinning、响应字段记录。工具调用根本性损坏 → 停并汇报。
- 429/402 立即停付费调用、保存、汇报，不降速重试。
  瞬时错误最多重试 1 次；400 不盲重试。
- 每集 append+flush+fsync 落盘 results/gate2_qwen35_9b/episodes.jsonl，
  manifest+ledger，resume 跳过已完成；partial 记 incomplete 并排除。
- 配置顺序交错打乱，避免时段混杂。
