# 预注册：输出预算扫描（2026-12-25，付费调用前写定）

用户批准（2026-12-25）："先做第一个"（输出预算扫描），上限 $0.4。
ICML 标准。与 Qwen 门检（gate2）并行跑；**本预注册在看到 gate2
任何结果之前写定，运行中不读 gate2 的 episodes/结果**，仅读其
ledger 的 spent_usd 总额以守每日 $1 guardrail。
背景见 `reports/idea_output_budget_confound.md`：Stage 2 中
max_tokens=800 时 44/240 集空答案（思考被截断），升到 4096 后
Base 成功率上升，但与任务/修复混杂，因果未立。本扫描在同一模型、
同一批题、同一配置下只变 max_tokens，隔离预算效应。
**本预实验结论用于设计正式实验（compute-matched 对照），不单独
作论文声称。**

## 设计
- 模型 `qwen/qwen3.5-9b`，provider pinning 与 gate2 完全一致：
  `provider.order=["deepinfra"]`、`allow_fallbacks=false`、
  `quantizations=["bf16"]`；逐集记录 model/provider/fingerprint/
  usage/cost/日期。
- 解码与 gate2 一致（reasoning enabled、temperature=0.7、top_p=0.95），
  唯一变量：agent 每轮响应 max_tokens ∈ {256, 512, 800, 2048, 4096, 8192}。
  注：max_tokens 是单轮响应上限（reasoning+content+tool_calls 合计），
  不是整集预算；记录实际 usage。
- 同 gate2 的 8 道 C2 题（034/016/036/028/012/015/010/020）
  × P1–P4 = 32 units，仅 Base 配置，6 个预算档配对，1 rep
  = 192 集。顺序交错打乱 seed 20261228。harness/评分与 gate2
  相同（路径完成、max 12 steps）；Base 无模块注入，无诊断调用。
- 并发 ≤4（gate2 占 6 路，共享 API）；每集 append+flush+fsync
  落盘 results/budget_sweep/episodes.jsonl，manifest+ledger，
  resume 跳过已完成，partial 记 incomplete 排除。

## 假设（跑前定死）
- H-a：成功率随预算上升后平台化；256→4096 单调不减（点估计），
  4096→8192 变化 ≤5pp（平台）。
- H-b：截断（任一轮 finish_reason=length）集中在 ≤800 档：
  800 档截断集占比 ≥20%，4096 档 ≤5%。
- H-c（方向性）：预算效应在静默故障（P3/P4）大于显式故障
  （P1/P2）。理由：显式故障信息已摆在明面，瓶颈是执行而非
  思考量；静默故障需要模型自己花推理去发现数值不对劲，
  预算是检测资源。判读：(静默 4096−800 成功率差) −
  (显式 4096−800 成功率差) > 0。
其余一切（暂时/永久细分、单题故事、与 gate2 配置的比较）
一律标 exploratory。

## 指标与分析
主指标：路径完成成功率。次：截断集占比、空最终答案占比、
每集 output tokens（completion，含 reasoning）、cost USD、
latency。分层：显式/静默、暂时/永久。
分析：各档成功率 + 相对 4096 档配对差（pp），按 8 道题
cluster bootstrap 95% CI（2000 次，seed 固定）；曲线数据表
（预算档 × 成功率/截断/output tokens/cost）。n 小，阈值判读
以点估计为准、CI 报不确定性，不做显著性钓鱼。

## 预算与停止规则
- 硬上限 $0.4（用户批准），breaker：本扫描累计 ≥$0.36 不再开新集。
  另：与 gate2 合计当日花费接近 $0.95（key-info 实查）即停，
  守每日 $1 guardrail。预估：低预算档便宜、高预算档贵，
  均值约 $0.001/集，总计约 $0.2。
- 429/402 立即停付费调用、保存、汇报，不降速重试；
  瞬时错误最多重试 1 次；400 不盲重试。
- 跑前/跑后查 key-info spend 对账，记入 ledger。
