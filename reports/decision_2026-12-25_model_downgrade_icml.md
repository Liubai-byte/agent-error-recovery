# 决策记录 2026-12-25：模型降级 + 强基线路线 + ICML 标准

用户 2026-12-25 决定（原话要点）：
1. 换用其他模型，模型降级（DeepSeek Flash 相对 ToolMaze C2 太强，Base 72%、Oracle 无提升空间）。
2. 先做简化版 D/R/V 小实验，但后期必须换上强基线（接近发表水平的完整系统对照）。
3. 以 ICML 要求对待本项目（设计、预注册、统计、复现性、声称范围均按 ICML 主会标准；注意 ICML 2027 摘要 2027-01-14、全文 01-22，时间极紧，是否真投 ICML 待用户定，标准先行）。

## 模型选择（OpenRouter 目录 2026-12-25 实查）
- 主模型候选：`qwen/qwen3.5-9b`，$0.085/$0.125 per M，支持 tools。Sentry 主实验正是 Qwen3.5-9B，对齐可比性最好。
- 第二家族稳健性：`meta-llama/llama-3.1-8b-instruct`，$0.02/$0.04，支持 tools。
- 强模型稳健性检查：保留 DeepSeek Flash（已有数据 Base 72%）。
- 估算单集成本（~7k 输入/1k 输出）：Qwen3.5-9B 约 $0.0007 ≈ ¥0.005，比 Flash 还便宜。

## OpenRouter 可复现性（ICML 写法）
可以指出用了什么模型，但必须钉死四件事并逐集记录：
1. 精确 model slug（如 qwen/qwen3.5-9b），不用 :free/:batch 等变体，不用 auto 路由。
2. provider pinning：指定单一推理服务商、禁止 fallback（provider.order + allow_fallbacks=false），记录 quantization（如 bf16/fp8）。
3. 每集记录响应里的 model 字段、provider、system_fingerprint（如有）、usage、日期。
4. 论文写明访问日期、温度/top_p/seed/max_tokens、工具调用格式；开源权重模型同时给出 HF 权重名，审稿人可本地复现。
风险：同一 slug 背后权重/量化可能被服务商悄悄更换；provider pinning + 指纹记录是主要防御。开源小模型这点优于闭源 API。

## 阻塞项
OpenRouter 认证转发仍 401 "Missing Authentication header"（2026-12-25 复测），key 本身有效性未被证伪。需解决：重新注册连接 / 用户本地自测 key / 换服务商（如 SiliconFlow 直连）。解决前不跑付费实验。

## 强基线路线（后期，预先承诺）
- 至少一个 Sentry 式完整系统对照：选择性介入判断 + playbook 检索 + 恢复核验。
- 声称收窄：信息通道层面交互，不声称复现某完整系统，除非强基线对照支持。
- 多实现敏感性（每机制强弱两版）为冲主会时的加分项，视时间决定。

## 认证已解决（2026-12-25）
用户重新录入同一把 key 后 key-info 返回 200，OpenRouter 认证通。注意：该 key 有每日 $1 预算上限（workspace guardrail，UTC 零点重置），实验设计需按天切分或请用户调高。尚未跑任何付费调用。

## Gate 2 结果（2026-12-25）：PASS
Qwen3.5-9B（OpenRouter/DeepInfra bf16 钉死）同 8 题门检 224/224 完成：
Base 31%、Oracle 84%（+53.1pp）、D +15.6pp、V +31.2pp、D+V 69%；
仪器全过。成本账本 $0.316 / key spend $0.405，上限 $0.5 内。
报告 reports/gate2_qwen35_9b_report.md，预注册 gate2_qwen35_9b_prereg.md。
结论：降级有效，可进正式实验设计（功效/任务预筛/预算需用户批准）；
强基线对照仍为后期承诺。注意 Base 贴区间下限、静默层近地板、
C2_task_028 Oracle 也救不了，正式设计须处理。

## 门检2结果（2026-12-25，Qwen3.5-9B）
PASS 四项全过：Base 31%（Flash 72%），Oracle 84%（+53.1pp），V 62%（+31.2pp，59%份额），D 47%，D+V 69%。静默层 Base 6% vs Oracle 81%。224/224，成本账本 $0.316/key spend $0.405，上限 $0.5 内。强基线 Sentry 式实现完成（46测试过，零付费）。输出预算扫描并行进行中（上限 $0.4）。下一步：功效分析定正式规模+任务预筛，用户批准后定预算；每日 $1 guardrail 约束大实验。
