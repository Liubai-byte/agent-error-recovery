# 正式实验 r1 预注册（便宜方案，2026-12-25）

用户批准：上限 **$14**，r1 先行，门槛到了补 r2。本文件在任何正式付费
调用之前写定。冒烟（≤4 集 C3）计入上限、单独存档、不进分析。

## 设计

- 题目：ToolMaze C2 100 题 + C3 100 题（HF `dongsheng/ToolMaze`，
  Apache-2.0；C3 parquet 2026-12-25 下载，clean-room harness，
  未复制无许可代码）。每题 4 种故障：P1 显式暂时、P2 显式永久、
  P3 静默暂时、P4 静默永久。共 800 单元。
- 配置（每单元配对）：Base / D / R / V / D+R / D+V / SENTRY，
  各 1 次（r1）= 5,600 集；Oracle 800 集（上限标尺）。合计 6,400 集。
- 模型：DeepInfra 直连 `Qwen/Qwen3.5-9B`（di_client），解码同趋势 r2：
  agent thinking 开、temperature 0.7、top_p 0.95、max_tokens 4096；
  诊断 thinking 关、temperature 0、JSON mode、max_tokens 1024。
  量化精度平台未返回，如实记录为 unconfirmed-default。
- 顺序：种子 20261230 全局随机交错；并发 8。
- R 案例库 / SENTRY playbook：由全部 C2+C3 其它题种子化，
  检索时按 task_id 排除当前题（防泄漏）；SENTRY frozen playbook
  （不在线学习，保证集间独立与可并行）。
- 逐集 append+fsync、manifest、ledger、断点续跑；预算 breaker：
  已花 + 在途预留（$0.0035/集）≥ $13.90 停发新集，硬上限 $14；
  402/429 立即停；瞬时错误最多重试 1 次；incomplete 不进分析。

## 假设（按可信度排序）

1. **T4**：核验价值静默层 > 显式层：
   (V−Base)|silent − (V−Base)|explicit > 0。
2. **D+V vs SENTRY**：点估计 D+V ≥ SENTRY（趋势两次约 +6.5pp）。
3. **H1**：静默层 D×R 交互 < 0（诊断+检索互相干扰）。
4. **H2**：静默层 D×V 交互 > 0（诊断+核验协同）。
   交互定义：(D+X − D) − (X − Base)，单元配对。

## 分段规则（写死）

补 r2（同设计、不同种子、合并分析）当且仅当 r1 同时满足：
(a) T4 点估计方向成立（>0）；(b) D+V ≥ SENTRY − 2pp。
否则停，报告后由用户决定。r2 合并规则：r1+r2 单元配对均值，
分析方法不变；平台漂移检查：r2 前小批 Base 对照落在 r1 ±15pp 带内。

## 分析

- 主分析：成功率（工具路径完成 + 非空终答），配置×故障层配对差，
  95% CI 用按题聚类的 bootstrap（200 题重采样，种子固定）。
- 次要：Oracle 头部空间归一化（(config−Base)/(Oracle−Base)，
  仅 Oracle>Base 单元）、strict_arg_success、C2/C3 分层、
  暂时/永久分层、触发率/截断/解析失败等仪器指标、单集成本。
- 不挑题、不挑配置报告；incomplete 与 breaker 截尾如实报告分布。

## 效度（提前堵审稿质疑）

- 故障分类显式/静默沿用 Bench2Robust/ToolMaze 的 2×2，非自创；
  静默为受控注入，结论只 claim 该操纵下规律。
- 组件抽象锚定 Sentry 已发表部件（诊断/playbook 检索/恢复核验
  ≈ D/R/V）；SENTRY 完整系统同台对照防稻草人；简化实现测机制，
  忠实版子集复核为后续既定步骤。
- Benchmark 为合成题、判定为工具覆盖：研究问题是组件组合的
  相对效应，同题配对使题目难度与判定松紧对所有配置一视同仁；
  strict_arg_success 作敏感性分析。
- 预筛已跳过（不省钱且引入选择偏倚讨论）；200 题全量，
  Oracle 头部空间作次要分层，不作筛选。

## 修正案（2026-12-25，用户批准续跑）
首跑并发 8 在 334 集后触发 429 停机。续跑改为并发 3；
429 时暂停 60 秒后该集重试一次，再次 429 则停机报告。
设计、假设、门槛、上限 $14 不变；已完成集不重跑。
修正案二（2026-12-25）：429 为模型忙/扩容（DeepInfra 文档建议短延迟重试、
不计费）。并发改 6；per-call 指数退避+jitter 最多 5 次重试，
429 持续 >10 分钟或 402 才停机；429 次数记入 calls_provenance。
修正案三（2026-12-25）：并发实测 6→291 eps/h、12→620、16→836
（各约15分钟窗口，429 均为 0，本地 load<0.5），固定并发 16
跑完余下及后续实验。记录见 harness/CONFIG.md 与 run.log。
