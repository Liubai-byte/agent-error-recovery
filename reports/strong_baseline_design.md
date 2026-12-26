# 强基线设计：Sentry 式完整系统（clean-room 实现）

日期 2026-12-25。用户批准："先做简化版，后期换上强基线；以 ICML 要求对待。"
实现：`harness/strong_baseline/sentry.py`，测试 `test_sentry.py`（离线 mock，零付费）。
依据：Sentry, Ji et al., arXiv:2610.02994（论文描述 clean-room 重写，未复制其代码；
其仓库 MIT，但为避免实现细节污染与许可证混杂，本实现只按论文机制描述）。
审计背景：`literature/G0_audit.md` Sentry 节。

## 为什么需要它（一句话）
审稿人质疑：简化 D/R/V 的交互 ≠ 发表水平完整系统的交互。强基线的作用是
对照组——若简化版测出的交互方向在强系统上不成立，声称必须收窄；
若成立，结论才有外部效度。它不是用来"打败"的稻草人，是用来证伪自己的。

## 组件映射（Sentry → 本实现）

| Sentry 组件 | 本实现 | 信息来源 | 简化/偏差 |
|---|---|---|---|
| 失败检测与路由（看最近 W=5 步） | `run_stage2.anomaly` 观测检测器 + 无效动作检查；history 窗口 W=5 | 工具输出本身（可观测） | Sentry 用 LLM 检测行为失败（循环、推理不落地）；我们检测工具输出异常。故障形态不同（注入故障 vs 自然失败），检测器必须适配，这是最合理的偏差，但须在论文明说 |
| Hard repair（无效动作→合规重试，立即检查） | 工具名不在可用集 / 参数非 JSON 对象 → 拒绝执行，返回错误说明让 agent 重试，计 `SentryHard` | 动作本身 | Sentry 还校验参数 schema 细节；我们只查工具名与参数类型（simulator 不执行真实参数校验） |
| Intervention-need check（选择性介入；Sentry 消融掉分最大，去掉后低于无辅助 0.136 vs 0.170） | `rule_need_check` 规则门 + 可选 `policy.need_check` LLM 接口。规则：显式错误→介入；已自恢复（换工具且结果正常）→抑制；静默异常 ≥2 条检测理由→介入；重复异常→介入；单条弱信号→只观察不介入（计 `Suppressed`） | 最近 W 步可观测事件 | Sentry 是 LLM 判断；规则版更便宜、可审计，但可能弱于 LLM 版。付费版二选一须预注册；建议主实验规则版（compute-matched 更干净），LLM 版作敏感性 |
| 诊断 | `policy.diagnose`，与简化 D 同一 JSON 契约与解析校验 | 任务+异常输出 | 与 D 相同是刻意的：隔离"系统整合"效应而非诊断质量效应 |
| 外部 playbook（隔离、检索 ≤k=5、同失败类型+标签重叠） | `Playbook`：BM25 检索，k≤5，同 failure_type 1.5× 加权；全 playbook 永不进上下文，只注入命中的 lessons | 种子：其他任务故障记录；在线：验证过的恢复 | **最大简化**：Sentry playbook 由自身验证恢复自进化；我们种子来自数据集其他任务的故障标签（与简化 R 同源，保证信息公平）。自进化路径已实现（见下），但种子来源不同须明说；若审稿人打这一点，补跑"空 playbook 冷启动在线积累"协议 |
| Recovery verification（H=10 步延迟核验，无任务奖励访问；仅验证过的恢复入 playbook） | `verify_recovery`：介入后 H=10 次调用内出现非异常结果（重试成功或换工具成功）且嫌疑工具不再复发异常 → recovered。只用可观测事件，**不读 simulator 的 perturbed 真值、不读 success** | 后续工具输出的检测器判定 | Sentry 用 LLM verifier 判"模式停止+有进展"；我们用确定性规则。更可复现，但判据更粗 |
| 独立证据核验（Sentry 无此件） | 软修复 note 附带我们 V 的 probe verdict（`verify_independent`） | 备用工具独立通道 | **偏差**：这是我们 V 的加入，使强基线 = Sentry + V。理由：不加则强基线在静默故障上信息弱于 D+V，对照不公平。`SENTRY-noverify` 消融可分离其贡献 |
| 自进化（verified lesson 入库） | `admit_lessons=True` 时 verified recovery 蒸馏为 lesson 入共享 playbook；检索时按 task_id 排除同任务，防泄漏 | 本 run 内先前集的验证恢复 | 蒸馏用模板而非 LLM（离线可审计）；付费版可换 LLM 蒸馏，须预注册。frozen（admit=False）对应 Sentry frozen-playbook 协议 |

## 配置与消融
`SENTRY`（全开）、`SENTRY-noselective`（无 need check）、
`SENTRY-noplaybook`、`SENTRY-noverify`、`SENTRY-nodiagnosis`。
与简化版对照的最小集：Base / D / R / V / D+R / D+V / SENTRY /
SENTRY-noselective。noselective 是关键消融：它近似"总是介入的完整系统"，
直接检验 Sentry 的核心主张在我们的故障形态下是否成立。

## 计算成本（compute-matched 对照用）
每次软介入额外成本：诊断 1 次 LLM 调用（与 D 相同，~1.5k 输入/≤240 输出
token 量级）+ BM25 检索（本地，零 API）+ V probe（simulator 本地调用，
零 API；真实部署是一次工具调用）+ note 注入带来的 agent 上下文增长
（lessons ≤5 条，约 300–600 token）。need check 规则版零 API；
LLM 版每次异常 +1 次小调用。recovery verification 规则版零 API。
即 SENTRY 单集额外 API 调用 ≈ 软介入次数（上限 3，实际由 need check 压低），
与 D 同量级——compute-matched 对照可按"额外调用数/额外 token"双口径报告，
并与 output-budget 扫描的 Base+预算臂对齐。

估算（Qwen3.5-9B，$0.085/$0.125 per M）：单次软介入约 $0.0002–0.0004；
单集若介入 1 次，总成本约为 Base 的 1.15–1.3 倍。付费跑前用冒烟实测校准。

## 接口兼容
episode 记录字段与 `run_stage2.run_episode` 对齐（triggers/module_events/
usage/cost/probe_log/tool_log/messages），triggers 扩展
SentrySoft/SentryHard/NeedCheck/Suppressed/VerifyRecovery；
module_events 含 need_rationale、lessons 及 origin、recovery_verification，
可直接进现有分析管线。playbook 跨集共享（Sentry 跨任务积累），
runner 须按预注册顺序串行或分片，**并行跑时 playbook 状态必须隔离或冻结**，
否则集间污染不可复现——这是与简化版并行跑法的关键区别。

## 付费评估前必须预注册的项
1. 协议：frozen playbook 还是 online admit；集顺序（online 时顺序即实验条件）。
2. need check 版本（规则/LLM）与规则阈值（≥2 理由、W=5、介入上限 3）。
3. playbook 种子协议：排除任务集、种子信息来源声明、k=5 与 BM25 参数。
4. 诊断/蒸馏模型与解码（同 gate2：qwen/qwen3.5-9b，provider 钉死）。
5. 对照集与主要对比（SENTRY vs D+V、SENTRY vs noselective），多重比较校正。
6. 预算上限与每日 $1 guardrail 切分；compute-matched 口径。
7. 声称范围：强基线是"Sentry 式"而非 Sentry 复现，论文措辞预先定死。
