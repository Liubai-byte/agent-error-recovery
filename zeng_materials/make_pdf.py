#!/usr/bin/env python3
"""Generate one-page brief PDF (mirrors one_page_brief.md).
Edit placeholders in BOTH files, then rerun:
  ~/workspace/agent_error_recovery/.venv/bin/python make_pdf.py
"""
import os
from weasyprint import HTML

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "one_page_brief.pdf")

html = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>Agent 恢复机制预实验一页纸简报</title>
<style>
@page { size: A4; margin: 12mm 14mm 10mm 14mm; }
body { font-family: "Noto Serif CJK SC", serif; font-size: 8.8pt; line-height: 1.45; color: #111; }
h1 { font-size: 14.5pt; line-height: 1.3; margin: 0 0 4pt 0; }
.sub { color: #444; font-size: 8.5pt; }
h2 { font-size: 10pt; margin: 7pt 0 2pt 0; }
p { margin: 2pt 0; text-align: justify; }
table { border-collapse: collapse; width: 100%; font-size: 7.8pt; line-height: 1.35; margin: 3pt 0; }
th, td { border: 0.4pt solid #b9c4d0; padding: 2pt 3pt; vertical-align: top; text-align: left; }
th { background: #eef2f7; }
</style></head><body>
<h1>Agent 恢复机制会互相干扰吗？一次预注册门检的负结果与测量教训</h1>
<div class="sub">[姓名] · [学校/专业] 大二 · [邮箱] · 2026 年 12 月<br>
一页纸简报：我做了一次小规模、预注册的预实验探索，结论是原设计测不出信号——想请教方向是否值得改、怎么改。所有实验 2026-12-24 完成，模型仅 DeepSeek Flash，总花费约 ¥5。</div>

<h2>问题</h2>
<p>Agent 工具调用失败时，常用恢复机制包括诊断（D，先判断哪里坏了）、检索历史案例（R）、核验（V，用独立证据对账）。单个机制有效不等于组合有效：我的问题是<b>两个机制一起开会不会互相干扰，且干扰方向是否取决于故障是否可见</b>——工具直接报错（显式故障）vs 悄悄返回错数据（静默故障）。预注册预测：静默故障下 D×R 为负（诊断瞎猜、检索放大错误），D×V 为正（独立证据纠正诊断）。</p>

<h2>做了什么（每一步先设门槛，不过就停）</h2>
<table>
<tr><th style="width:15%">阶段</th><th style="width:34%">内容</th><th style="width:14%">规模/花费</th><th>结果</th></tr>
<tr><td>G0 文献审计</td><td>查 Sentry、EDGAR、Bench2Robust、Jin et al. 等是否已做同构实验</td><td>0 元</td><td>泛化 claim 已被占；存活的只有“交互×故障可观测性”</td></tr>
<tr><td>Stage 1 冒烟</td><td>ToolMaze，Base/D/D+R/D+V</td><td>20 集 / ¥0.15</td><td>管线通；永久故障 0/8，模型不肯换工具</td></tr>
<tr><td>Stage 2 小析因</td><td>6 配置 × 40 单元（显式/静默各半）</td><td>240 集 / ¥2.35</td><td>两预测方向都反了，但置信区间宽 55–115 个百分点</td></tr>
<tr><td>Bug 审计与修复</td><td>查 harness 构念效度</td><td>验证约 ¥0.04</td><td>四个测量污染全部修复（见下）</td></tr>
<tr><td>操纵检验门</td><td>加 Oracle 组（直接告知故障与替代工具）测天花板</td><td>224 集 / ¥2.51</td><td><b>门未通过</b>：Base 已 72%，Oracle 也是 72%</td></tr>
</table>

<h2>关键发现（负结果为主）</h2>
<p>1. <b>测法没有空间。</b>修复后 Base 成功率 72%、永久故障后 93% 会自己切换工具；Oracle（标准答案式提示）总体不优于 Base（+0.0 个百分点，95% CI [−18.8, +18.8]）。失败主要来自 8 道题中的 2 道和后续步骤遗漏，不是恢复行为。原计划 7,200 集正式实验（约 ¥81）因此没有跑——跑了也主要是测题目异质性与采样噪声。</p>
<p>2. <b>测量污染比效应更值得警惕。</b>审计发现：诊断输出解析失败 60/135，且集中在静默故障（64% vs 显式 18%），正好污染核心对比；temperature=0 在思考模式下实际无效（温度被忽略、top_p 被钳 ≥0.95）；核验最初没有独立证据、只是复述检测器报警；异常检测器在调参的 10 道题上检出 100%、全量静默检出仅约 70%；输出上限 800 把思考截断，44/240 集空答案算失败。修复后：诊断解析验证 30/30、门检中 0/96 失败；核验改探针调用替代工具对账（离线静默判不一致 94%、干净误判 0%）；通用检测器静默覆盖约 85%、误报约 1.6%。</p>
<p>3. <b>探索性信号（不作结论）。</b>D+V 在门检中描述上最高（81%，比 Base +9.4 个百分点），但区间宽、非预注册标准，只能算待复测假设。Stage 2 的方向翻转发生在污染未修时，不作证据。</p>

<h2>一个我自己的想法：输出预算是隐藏混杂因素</h2>
<p>输出上限 800→4096 与 Base 变强同时发生（未证因果）。“多给计算更强”本身不新，但三点可能新：① benchmark 论文常不报 max_tokens 与截断率，跨论文比较可能部分在比输出预算；② 同等 token 预算花在诊断/核验上 vs 让 Base 多想一会儿，哪个划算（compute-matched 对比，负结果也有价值）；③ 成功率-预算曲线形状可能随故障可观测性不同（显式故障缺信息、静默故障缺计算）。</p>

<h2>没做什么（边界）</h2>
<p>没有正式实验；单模型、单 benchmark（ToolMaze C2，结构规整、替代工具现成）；R 是模板案例+关键词匹配，有稻草人风险；评分以路径完成为主，不查答案正确性。</p>

<h2>想请教的问题</h2>
<p>1. 这条线值得改测法继续（筛中间难度题、换恢复指标、更难的故障 regime），还是应该换问题？<br>
2. 输出预算混杂这个角度，在您看来是评测方法学的好问题，还是已被 test-time scaling 覆盖？<br>
3. [希望：15–30 分钟讨论 / 了解 RA 机会 / 其他——按实际情况填]</p>
<p class="sub">代码、预注册设计、逐集原始记录与审计报告均可提供。</p>
</body></html>"""

HTML(string=html).write_pdf(OUT)
print("written", OUT)
