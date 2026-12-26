# 趋势扫描预注册（半程，2026-12-25，付费调用前写定）

用户批准：先用 OpenRouter 跑半个趋势扫描。硬上限 **$0.45**
（今日 key 剩余额度 $0.463，2026-12-26T00Z 重置；跑前实查）。
breaker：累计 ≥$0.40 不再开新集（留并发在途余量，保证不超 $0.45）。

## 目的（趋势，不是结论）
正式实验（~8,400 集）前的小扫描：方向对不对、强基线 SENTRY
第一次真实模型同台表现如何。r=1、n=32/配置，噪声大
（成功率 SE ~9pp），一切只作趋势判读，不进论文当结果，
不做显著性声称。趋势明显反了 → 先改设计再放大。

## 设计
- 同 gate2 的 8 道 C2 题 × P1–P4 = 32 units，配对跨 8 配置：
  Base/D/R/V/D+R/D+V/**SENTRY**/Oracle，r=1，共 256 集。
  顺序交错打乱 seed 20261228，并发 6。
- 模型/解码/harness 与 gate2 完全一致：`qwen/qwen3.5-9b`，
  provider 钉 DeepInfra bf16、allow_fallbacks=false；
  agent reasoning on、temp 0.7、top_p 0.95、max_tokens 4096；
  诊断 reasoning off、temp 0、JSON mode、1024。
- SENTRY（首次付费评估，协议在此定死）：frozen playbook
  （admit_lessons=False，并行安全）；种子 = 其他 C2 任务故障记录，
  排除这 8 题 + 检索时按 task_id 再排除（双防泄漏）；
  need check = 规则版（W=5、静默 ≥2 理由介入、介入上限 3）；
  诊断与 D 同契约；playbook BM25 k≤5；含 V probe
  （Sentry+V 偏差，见 strong_baseline_design.md）。
  声称措辞：\"Sentry 式\"，非 Sentry 复现。
- 评分 = 路径完成（同 gate2）。每集 append+fsync 落盘
  results/trend_scan/，manifest+ledger，resume 跳过已完成，
  partial=incomplete 排除。429/402 立停不降速重试；
  瞬时错误最多重试 1 次；400 不盲重试。
- 成本：响应 usage.cost 记账，跑前/后 key_spend 对账。
  预估 256 × ~$0.0018 ≈ $0.46——贴上限，breaker 可能截尾；
  截尾时如实报告完成集数与缺失分布，不补跑超 cap。

## 趋势假设（跑前定死，点估计判读）
- T1 强基线：SENTRY ≥ D+V（完整系统不弱于简化组合）。
  若 SENTRY 明显低于 V/D+V → 查 need check 抑制过度/playbook 拖累。
- T2 交互方向（v0.2）：H1 D×R 静默层为负
  （(D+R)−D−R+Base < 0，silent）；H2 D×V 静默层为正。
  只看符号与量级，不要求 ≥5pp（r1 无此精度）。
- T3 R 拖累：R ≤ Base 或 (D+R) ≤ D（gate2 R 50% 曾高于 Base，
  此处复核方向）。
- T4 静默层效应最大：V−Base、SENTRY−Base 在 silent 层
  大于 explicit 层（信息而非算力，呼应 budget sweep）。
- 描述：各配置成功率/分层、Oracle 上限复核、SENTRY 触发/
  抑制次数、单集成本、截断率、诊断解析失败。
