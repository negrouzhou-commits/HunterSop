# GitHub 开源对标：岗位分析 / 人岗匹配 / 胜任力

> 检索日期：2026-12-25 ｜ 数据源：GitHub Search API（按 stars 排序）+ 逐个读 README
> 结论：**没有「业内机构认证」的开源模型**；但有 5 个仓库把 v2.0 的做法（红线 gate → 锚定评分 → 原文引用 → 偏见审计）已经写成代码，可直接借鉴；另有 1 个官方评测基准可用来验。

## 1. 最值得直接参考（招聘方筛选 / 评分）

| 仓库 | ★ | License | 最近更新 | 它有什么 | 我们取什么 |
|:--|--:|:--|:--|:--|:--|
| [sliday/resume-job-matcher](https://github.com/sliday/resume-job-matcher) | 280 | **无 License** | 2026-08 | 漏斗：embedding 预筛 → 硬约束 gate（带 severity，silence 不算 fail）→ 7 个 criterion 锚定 0–4 分 → 评分前先引原文 span → 加权平均（权重从 JD 提取） | 红线 gate / 证据锚 / 行为锚 / 分数当 band |
| [abhay-yemekar/candidlens](https://github.com/abhay-yemekar/candidlens) | 9 | MIT | 2026-12 | JD → 5–8 条加权 criterion + 0–5 锚定；每条：分 + rationale + confidence + 原文 span；quote 不在简历里就 withhold；bias audit（four-fifths rule）；hash-chained 审计日志；interview kits | 覆盖度 / 偏见防线 / 16 问 / 校准 |
| [he-yufeng/FindJobs-Agent](https://github.com/he-yufeng/FindJobs-Agent) | 252 | MIT | 2026-12 | LLM 读 JD：学历/专业要求、skill tags 1–5、job taxonomy；简历解析 + skill 打分 + match %；JD → mock interview | JD 结构化、能力标签、16 问 |
| [ouxxyy/jd-resume-match](https://github.com/ouxxyy/jd-resume-match) | 1 | MIT | 2026-12 | 中文；确定性 jd-match-rubric 可复算；原文行号证据链 `L1..Ln`；279 tests；本地 stdio MCP | 证据可复算、原文可审计 |
| [srbhr/Resume-Matcher](https://github.com/srbhr/Resume-Matcher) | 29.7k | Apache-2.0 | 2026-12 | 最大最活跃；简历 builder + matching + 100+ LLM | ⚠️ 偏求职者侧（改简历过 ATS），只参考解析 / embedding |

### 1.1 sliday/resume-job-matcher（最接近我们 v2.0 的工程实现）

- 7 个 criterion：language proficiency、education、years of experience、technical skills、certifications、soft skills、location。
- 0–4 锚定档：4=100「直接、具体、可验证、满足或超过要求」｜3=75「明确接近，小缺口」｜2=50「部分/相邻证据，自述无佐证」｜1=25「弱/擦边」｜0=无证据。
- **先引原文、再打分**：模型必须先 quote 决定性的 resume span，然后才给分。
- gate 的硬约束是 pass/fail（带 severity）；blocking 的失败 → 直接淘汰并引用 disqualifying span；**silence 不当作失败**（对应我们「待核实 ≠ 不过」）。
- 最终分 = weighted mean；权重从 JD 提取；criterion 0 分按权重亮红旗。
- README 自述边界：「分数是补偿性的；硬约束归 gate」「同一简历同一 JD 跨模型可差 20+ 分，把分数当 band，不当测量」。
- ⚠️ **无 License** → 只能读思路，不能复制代码。

### 1.2 abhay-yemekar/candidlens（证据链 + 偏见审计最完整）

- 贴 JD → 自动给 5–8 条 weighted criteria + anchored 0–5 评分；可编辑、版本化、可导出。
- 每条 criterion：分数 + rationale + confidence + quoted evidence（精确到字符 span）。
- **quote 不在简历里 → 不给分**（withhold，不猜）。
- bias audit：per-group selection rates、EEOC four-fifths rule、demographic parity（人口统计是 opt-in 自报）。
- 决策要写理由，进 hash-chained 审计日志（可查篡改）。
- interview kits：从 rubric 生成 probe questions + 要听的证据。
- `evals/`：benchmark dataset + accuracy / consistency / bias harness。

### 1.3 其它三个的要点

- **FindJobs-Agent**：JD → 学历/专业要求、skill tags（1–5）、job taxonomy；简历解析 + skill 打分 + match %；JD → AI mock interview。
- **jd-resume-match**：中文、确定性公式可复算、原文行号 `L1..Ln` 证据链、279 tests、MCP；自己声明「分数是规则下的证据覆盖，不是 ATS 官方评分」。
- **Resume-Matcher**：星最多，但主线是求职者改简历；招聘方侧只借鉴 PDF 解析 / embedding 预筛。

## 2. 技能本体 / 技能抽取

| 仓库 | ★ | License | 说明 |
|:--|--:|:--|:--|
| [KonstantinosPetrakis/esco-skill-extractor](https://github.com/KonstantinosPetrakis/esco-skill-extractor) | 33 | MIT | 从 JD / CV 抽 ESCO skills + ISCO 职业 |
| [kris927b/SkillSpan](https://github.com/kris927b/SkillSpan) | 71 | MIT | job posting 的 skill span 抽取（研究代码） |
| [nestauk/skills-taxonomy-v2](https://github.com/nestauk/skills-taxonomy-v2) | 43 | MIT | TextKernel 数据生成 skills taxonomy |
| O*NET 官方数据（非 GitHub） | — | 公开 | https://www.onetcenter.org/database.html（可下载） |

## 3. 评测基准

- [TalentCLEF](https://github.com/TalentCLEF) 组织：`talentclef_tutorials`、`talentclef25_evaluation_script`、`talentclef26_evaluation_script`（MIT）。
- TalentCLEF 2026 Task A：**Contextualized Job-Person Matching**（给 JD 对 CV 排序，EN / ES / 跨语言）；Task B：job-skill matching。
- 数据在 Zenodo（2026 corpus），许可见 Zenodo 页面；可拿来做检索指标（nDCG / MRR 等）评测。

## 4. 偏见 / 公平性

| 仓库 | ★ | License | 说明 |
|:--|--:|:--|:--|
| [jbarach2012/AIBF_API](https://github.com/jbarach2012/AIBF_API) | 197 | Apache-2.0 | explainable bias-detection firewall；对 ATS 评分做特征归因（线性模型下 = SHAP），flag 被受保护属性代理驱动的决策 |
| [BiDAlab/FairCVtest](https://github.com/BiDAlab/FairCVtest) | 23 | 无 | CV 筛选公平性测试集（研究） |

## 5. ATS / 流程

- [opencats/OpenCATS](https://github.com/opencats/OpenCATS)（★803）— 开源 ATS / recruitment CRM（staffing agency 向）。
- [nueno-co/nueno](https://github.com/nueno-co/nueno)（★269，AGPL-3.0）— 开源 ATS。

## 6. 研究 / 小仓库（可选）

- [flust/DPGNN](https://github.com/flust/DPGNN) — person-job fit 的双向选择偏好（研究代码）。
- [manthan-raut/Hiring-Pannel-Skill](https://github.com/manthan-raut/Hiring-Pannel-Skill) — 七个 reviewer 角色的 hiring panel（可对应我们的三角判定）。
- [Pedagogue-Systems/ai-matching-consistency-eval](https://github.com/Pedagogue-Systems/ai-matching-consistency-eval) — 跨模型 resume→job 匹配一致性评测。
- [Hungreeee/Resume-Screening-RAG-Pipeline](https://github.com/Hungreeee/Resume-Screening-RAG-Pipeline)（Apache-2.0）、[deepakpadhi986/AI-Resume-Analyzer](https://github.com/deepakpadhi986/AI-Resume-Analyzer)（MIT）。

## 7. 映射到我们 v2.0 的 gap

| 我们的 gap | 可参考 |
|:--|:--|
| 红线 gate 与 score 分开 | sliday：gate + severity + silence 不算 fail |
| 原文引用要可验证 | candidlens：quote span 校验，quote 不在简历 → withhold |
| 评分锚定 | sliday 0–4 anchors；candidlens 0–5 anchored scale |
| 权重来自 JD | sliday weights from JD；candidlens JD → 5–8 weighted criteria（可编辑、版本化） |
| 证据等级 | candidlens confidence + evidence span |
| 偏见审计 | candidlens four-fifths rule；AIBF 特征归因 |
| 16 问 | candidlens interview kits（rubric → probe questions） |
| 评测 | TalentCLEF（job-person matching 数据集 + eval script） |

## 8. 许可证 / 使用边界（重要）

- **无 License**（sliday、FairCVtest、DPGNN 等）→ 默认 all rights reserved：只能看思路，不能复制代码。
- MIT / Apache-2.0：可复用，需保留版权与许可声明。
- AGPL：谨慎（nueno、open-resume 等）。
- **这些仓库都不提供信效度验证**：它们也是 LLM + rubric 的工程封装，不是经过验证的心理测量工具。
- sliday README 自述：同一简历同一 JD 跨模型可差 20+ 分 → 分数当 band，不当测量。
- 所有仓库的评分都只是 screening aid，不是录用决定。

## 9. 建议落地顺序

1. 先借 sliday 的 gate → anchor → quote 流程 + candidlens 的 quote 校验，改写 match-scorer 的输出结构。
2. 用 jd-resume-match 的确定性公式思路做一个可复算的小脚本（可选）。
3. 用 TalentCLEF 的数据做评测集。
4. 技能抽取：ESCO extractor / SkillSpan（需要自动化时）。

## 10. 已落地（2026-12-25，rubric v3.0）

上表第 1 步已实现，rubric 升 v3.0：

| 借鉴点 | 来源 | v3.0 落地位置 |
|:--|:--|:--|
| hard constraints 是 pass/fail **gate**，与分数分离 | sliday | rubric §1 gate 三值 + severity（blocking / important / soft） |
| **silence 永不当作失败** | sliday | rubric §1：简历没写 ≠ 不过，只有明确冲突才算 |
| 先引原文 span，再给分 | sliday / candidlens | rubric §4 引用纪律；SKILL Step 2 铁律 |
| quote 不在档案里 → **withhold 不给分** | candidlens | `scripts/match_gate_check.py` 自动核对（找不到即 FAIL） |
| 每条 criterion 带 confidence | candidlens | rubric §5 逐维置信度（高/中/低） |
| 分数是 band 不是测量 | sliday README | rubric §6 注明跨模型可差 20+ 分 |
| rubric 可版本化 | candidlens | 候选池条目写「rubric 版本」；模板已加字段 |
| interview kits：rubric → 追问 + 要听的证据 | candidlens | rubric §9 面试追问；`interview-prep` 已接收该字段 |
| 群体审计（four-fifths rule） | candidlens | rubric §11 偏见防线 |
| 证据逐字可复算 | jd-resume-match | `match_gate_check.py` 的归一化比对（全角→半角、去标点） |

**未落地（留作后续）**：
- embedding 预筛（sliday `--prefilter`）→ 我们用 hlc 平台筛选器 + 粗筛，不急。
- 确定性公式复算（jd-resume-match）→ `match_gate_check.py` 只校验结构与引用，还没做分值公式独立复算引擎。
- TalentCLEF 评测集 → 尚未接入；等有 ≥10 案回测数据后再用。
- hash-chained 审计日志（candidlens）→ 案件档案 append-only 已部分满足，但无哈希链。
