---
name: match-scorer
description: 猎头侧人岗匹配 skill。输入候选人简历（结构化档案）与岗位卡，输出候选池条目：硬门槛 gate 判定（过/不过/待核实 + severity）+ 5 维定性结论与匹配评分（每维挂简历原文引用 + 证据等级 E1–E4 + 置信度）、核心亮点、≥2 个风险疑点、面试追问、录用建议（录用 / 初试 / 淘汰）+ 触达分级（A/B/C）。判断口径是这个人值不值得推给客户，不是值不值得投。当用户要人岗匹配、匹配这个候选人、判断能不能推、给候选人打分、看简历和 JD 匹配吗、判断这个候选人合不合适时使用。
license: MIT
compatibility: 读原始 PDF/DOCX 需 pypdf 或文本抽提；引文核验需 python3 运行 scripts/match_gate_check.py。
allowed-tools: Read Write Edit Bash Glob Grep
metadata:
  version: "1.0.0"
---

# 人岗匹配器（match-scorer）

> 视角：**猎头**——判断「这个候选人值不值得推给客户」。
> 输出写回案件档案「候选池」（append-only，每人一条）。
> 分工：本 skill 只做「简历 vs 这个 JD 合不合」，不评简历本身质量。

## 输入
- 岗位卡（案件档案第 2 节，来自 `job-card-builder`）。
- 候选人简历：结构化档案（candidates/*.md）或原始 PDF/DOCX 均可，直接读取（PDF 用 pypdf / 文本抽提）。

## 工作流

### Step 0 读档案 + 准备输入
- 读岗位卡：成功标准、能力权重、红绿线、行业快照、目标公司清单、薪资水位。缺「成功标准」→ 先用「岗位内核 + 能力权重」推 3 条暂定，标「待核实」。
- 读候选人简历：结构化档案直接读；原始 PDF/DOCX 抽文本后读。
- 口径：`references/matching-rubric.md` v3.0（对标 O*NET / SHL UCF / Korn Ferry / SIOP / ISO 10667 等；工程流程参考 sliday/resume-job-matcher 与 candidlens，出处见 `references/benchmark-top-models.md`、`references/github-open-source.md`）。
- **rubric 版本**：条目里写清用的哪版 rubric（如 `rubric v3.0`），权重与锚点改动后可回溯。

### Step 1 简历质量初筛（快扫，可选）
- 快速扫一眼简历本身硬伤（无量化成果、关键信息缺失）。
- 硬伤严重 → 建议淘汰或要求补材料，不必进详细匹配。

### Step 1.5 硬门槛 Gate（先于打分，一票否决）
- 逐条读岗位卡「红线」，每条做 **过 / 不过 / 待核实** 判定，并标 **severity**（blocking / important / soft，见 rubric §1）。
- **blocking 不过 → 录用建议直接「淘汰」**；important 不过 → 建议最高「初试」；soft 不过 → 只进风险疑点。
- 判定只在 5 维打分之前做，**禁止折算进连续分**（分数是补偿性的，硬约束归 gate）。
- 「待核实」≠「过」：信息不足标「待核实」并挂**核实动作 + 截止时间**；未核实前不得标「初试/录用」。
- **沉默不是失败**：简历没写不等于不过，只有明确冲突才算「不过」。
- 红线命中写进「风险疑点」：❌ 硬命中（blocking 不过）/ ⚠️ 边缘（important 不过 / 待核实）。

### Step 2 5 维匹配（核心）
按 `references/matching-rubric.md` v3.0 逐维给「结论 + 分数 + 证据等级（E1–E4）+ 置信度」，每维：
- 结论：强 / 中偏强 / 中 / 中偏弱 / 弱（对应分与行为锚见 rubric §2.1）
- **证据等级 E1–E4**（E1 直接负责 + 量化 → 可到 90；E2 ≤72；E3 ≤65；E4 无原文 → 待核实不计分）
- **简历原文引用**（关键技能 / 项目 / 经历的原句）
- **置信度**：高 / 中 / 低（rubric §5）
- 一句话理由

5 维（v2 权重）：技能匹配 45%、行业/公司背景 15%、经验年限 10%、动机稳定性 15%、薪资匹配 15%。
按 rubric 权重算**综合匹配分**（0–100）= 已定档维度的加权均值；同时写**覆盖度**（已定档权重 / 100%）。某维没信息 → 标「待核实（不计分）」，不要默认给 65。覆盖度 <60% → 不得给「录用」。

**引用纪律（铁律）**：引用必须**逐字**来自候选人档案，不得改写/拼接/润色；引不出来 → 该维**不给分**（标待核实），不允许「意思上大概有」。由 `scripts/match_gate_check.py` 自动核验。

### Step 3 三角判定（交叉验证，视角交叉，不是 assessment center）
从 HR / 用人经理 / 客户老板三个角色各问一遍，任一角色「红灯」都要写进风险疑点（见 rubric）。

### Step 3.5 需求—供给匹配（needs–supplies fit，单列，不计分）
按 rubric §7：候选人要什么（薪资 / 职级 / 地点 / 平台 / 发展 / 稳定性）vs 岗位能给什么 → 差距写进风险疑点，影响触达分级；无证据标「待核实」。

### Step 4 输出候选池条目
- 5 维结论 + 每维分数 + **证据等级 E1–E4** + **置信度**（挂引用）
- **综合匹配分**（0–100，加权）+ **覆盖度**（已定档权重 / 100%）
- **需求—供给匹配**（needs–supplies fit，单列，不计分）
- 核心亮点 3–5 条（面向客户推荐的卖点）
- 风险疑点 ≥2 条（客户可能挑战的点 + 你的应对）
- **面试追问 2–3 条**（问什么 + 要听到什么证据，挂 E 等级）——只从低置信维或风险疑点派生
- 录用建议：录用 / 初试 / 淘汰 + 一句话理由
- **触达分级（匹配度 × 流动意向）**：A 级（高匹配+高流动）第一时间定制触达；B 级（高匹配低流动 / 中匹配高流动）长期培育；C 级（中低匹配）标准化话术快筛。流动意向从可观察信号判（近 3–6 个月换岗/换项目、所在企业业务调整期、薪酬明显低于市场），**单一弱信号（换头像/改签名）不算，信号须交叉验证**；无信号标「待观察」。
- 简历路径 + **平台来源句柄**（猎聘 `res_id_encode` / 详情 URL；来自平台抓取的必须有，供后续细抓/触达/回捞直接定位）

### Step 5 自检（Eval）+ 写回
- 每维结论 + 分数 + 证据等级（E1–E4）+ 置信度挂简历原文引用；疑点 ≥2；建议明确；综合分 + 覆盖度已给。
- 待核实维未计分（不默认 65）；覆盖度 <60% 未给「录用」；需求—供给匹配已列。
- **跑闸门**：`python3 skills/match-scorer/scripts/match_gate_check.py <候选池.md>` 有 FAIL → 先修再写回（引文对不上 = withhold，不许给分）。
- 分数只作参考、不作验收依据（验收看引用 / 证据等级 / 疑点 / 建议）。
- 触达分级已给；流动意向结论挂可观察信号来源，无信号标「待观察」（不拿单一弱信号充数）。
- 写回案件档案「候选池」append-only，标时间戳。

## 输出规范
- 中文；引用简历原文用引号标出。
- 推断项标「待核实」，禁止编造简历里没有的事实。
- 薪资 / 动机等推断，标注来源（简历原文 / 推断）。

## 参考文件索引
| 文件 | 用途 |
|:--|:--|
| `references/matching-rubric.md` | 5 维 rubric v3.0：gate severity + 行为锚（BARS）+ 证据等级 E1–E4 + 置信度 + 覆盖度 + 面试追问 + needs–supplies |
| `references/benchmark-top-models.md` | 公开模型对标：O*NET / SHL UCF / Korn Ferry / SHRM / SIOP / ISO 10667 / 效度证据 |
| `references/github-open-source.md` | GitHub 开源对标：sliday/resume-job-matcher、candidlens、TalentCLEF 等（含 License 提醒） |
| `references/entry-format-sample-v3.md` | v3.0 条目格式样例（合成数据）——写新候选池条目照这个抄 |

## 脚本
| 脚本 | 用途 |
|:--|:--|
| `scripts/match_gate_check.py` | 候选池条目闸门：引文逐字核对、证据等级与封顶、待核实维计分、gate 与建议一致性、加权验算 |
| `scripts/tests/test_match_gate_check.py` | 上述脚本自测（8 用例） |

> 运行（仓库根）：`python3 skills/match-scorer/scripts/match_gate_check.py <候选池.md>`
