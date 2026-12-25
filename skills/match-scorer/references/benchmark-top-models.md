# 公开模型对标：JD 解读与人岗匹配

> 日期：2026-12-25 ｜ 配套：`matching-rubric.md` v2.0
> 结论：原 rubric 是自研；本文件用业内公开模型把它升级为「有依据的自研」。
> **对外口径**：说「对标业内公开方法论自研」；**不得**说「采用 Korn Ferry / SHL 的模型或测评」——那些是商业授权产品，我们没买也没做认证。
> 开源实现参考：`github-open-source.md`（sliday/resume-job-matcher、candidlens、TalentCLEF 等）。

## 1. 岗位分析 / JD 解读：对标谁

| 模型 | 出处 | 结构（原文要点） | 我们取什么 |
|:--|:--|:--|:--|
| **O*NET Content Model** | 美国劳工部 O*NET Resource Center，O*NET 31.1（2026-12） | 六大域：Worker Characteristics（Abilities / Work Styles / Work Values / Interests）、Worker Requirements（Skills / Knowledge / Education）、Experience Requirements（Experience & Training / Licensing）、Occupational Requirements（Work Activities / Work Context）、Occupation-Specific（Tasks）、Workforce Characteristics | JD 解读的六域检查表；补上原来缺的 Work Styles / Work Values / Work Context / Tasks |
| **SHL Universal Competency Framework (UCF)** | SHL；Bartram (2005) JAP；2001 发布、2019 更新 | 8 Broad Factors → 20 Competencies → 96 Skills；competency = 可观察行为簇 | 能力项必须写成可观察行为，不写形容词 |
| **Korn Ferry Success Profile / KFLA** | Korn Ferry | Success profile = competencies + traits + drivers + cognitive abilities；KFLA 38 条 competency，4 因子 Thought / Results / People / Self | 岗位卡先写「成功标准（Success Profile）」，再倒推能力；区分 能力 / 特质 / 动机 / 认知 |
| **SHRM BASK 2025** | SHRM | 9 条 behavioral competencies + 1 条 technical；每条：Definition → Key Concepts → Sub-competencies → Proficiency Indicators | 每条能力写成四层：定义 / 关键概念 / 子能力 / 熟练度行为指标 |
| **OPM ECQs**（2025-10 更新） | 美国 OPM | 5 个 ECQ，每个挂 sub-competencies（2025 版已换新） | 公共部门高管胜任力写法（参照） |
| **Korn Ferry Hay Guide Chart–Profile** | Korn Ferry Hay Group | 岗位价值三因素：Know-how / Problem-solving / Accountability（输入–转化–输出） | 给岗位「称重」：校验 JD 的 title 与真实职级、薪资带宽是否对齐 |
| **Mercer IPE** | Mercer | 5 因素：Impact / Communication / Innovation / Knowledge / Risk | 同上，另一套岗位价值标尺（备选） |

## 2. 人岗匹配 / 评估方法：效度证据

**Schmidt & Hunter (1998) 与 Sackett et al. (2022) 对整体绩效的预测效度**

| 评估方法 | Schmidt & Hunter 1998 | Sackett et al. 2022（修订后） |
|:--|--:|--:|
| 工作样本测试 work sample | .54 | .33 |
| 结构化面试 structured interview | .51 | .42 |
| 一般认知能力 GMA | .51 | — |
| 工作知识测试 job knowledge | .48 | .40 |
| 尽责性 conscientiousness | .31 | .21 |
| 非结构化面试 unstructured interview | .38 | .19 |
| 评估中心 assessment center | .37 | — |
| 推荐信 reference check | .26 | — |
| 工作年限 years of experience | .18 | .07 |
| 教育年限 years of education | .10 | — |
| 年龄 age | .01 | — |

读法：
1. **结构化方法**（结构化面试 .42–.51）远高于非结构化（.19–.38）。
2. **工作年限 / 教育年限几乎不预测绩效**（.07–.18 / .10）→ 只能当门槛，不能当分数主力。
3. 最有效的是**工作样本 / 工作知识** → 简历侧只能用「可核验的产出与案例」当代理。
4. Sackett (2022) 把旧数字整体下修 → 引用时两版都给，不只挑大的。

**规范与理论**

- **SIOP Principles (5th ed., 2018)**：效度证据 = 内容 / 效标 / 内部结构 / 反应过程 / 后果；效度是「证据 + 论证」，不是测验的固有属性。
- **SIOP (2023) AI-based assessments 建议**：以工作分析为基础，要有效度证据、防偏见、可解释。
- **ISO 10667-1/-2:2020**：评估服务交付的质量要求（客户侧 + 服务提供方侧）。
- **OPM Structured Interview**：同一套预设问题、同一顺序、同一评分量表与标准。
- **BARS（行为锚定评分）**：每个分数点写可观察行为，不写「强 / 弱」这种形容词。
- **Critical Incident Technique（Flanagan, 1954）**：从关键事件提炼有效 / 无效行为 → 用来定成功标准与锚点。
- **人岗匹配理论（Edwards 1991；Kristof 1996）**：P-J fit 有两面——Demands–Abilities（要求 vs 能力）与 Needs–Supplies（候选人需求 vs 岗位供给）。原 rubric 只覆盖了前者。
- **Assessment Center Guidelines (2015)**：工作分析驱动 + 多评委 + 模拟练习。**我们的「三角判定」不是 assessment center**（无模拟、无受训评委），别对外混用名头。

## 3. 差距 → v2.0 处置

| # | v1.0 现状 | 对标 | 差距 | v2.0 处置 |
|:--|:--|:--|:--|:--|
| 1 | 只有 JD 文本 + 措辞信号推权重 | OPM：job analysis 是所有评估的 foundation；KF Success Profile；O*NET | 没有「成功标准」，没有工作分析 | 岗位卡加 **成功标准 3–5 条**；match-scorer 先读成功标准 |
| 2 | 只评 Skills / 经验 | O*NET 六域 | 缺 Work Styles / Work Values / Work Context / Tasks | 岗位卡加「工作情境」「关键任务 5–8 条」；match 加 needs–supplies |
| 3 | 挂原文引用 | BARS / SIOP | 证据没有等级 | 加 **E1–E4 证据等级**（见 rubric §3） |
| 4 | 「强 / 中 / 弱」形容词 | BARS | 没有行为锚点 | 每维 5 档写 **行为锚**（rubric §2.1） |
| 5 | 未知薪资给 65 | SIOP 效度 / 不编造 | 缺数据被当中间分 | 未知 → **待核实不计分**；综合分按已定档权重归一化 + 报**覆盖度** |
| 6 | 经验年限权重 15% | 效度：工龄 .07–.18 | 权重与效度倒挂 | 技能 45 / 行业 15 / 经验 10 / 动机 15 / 薪资 15 |
| 7 | 只测 Demands–Abilities | P-J fit 两面 | 没有 Needs–Supplies | 加 **需求—供给匹配**（单列，不计分） |
| 8 | 无信效度、无回测 | SIOP / ISO 10667 | 没有校准 | 案件关闭回测：推荐→面试→offer→入职→试用期；≥10 案再调权重 |
| 9 | 三角判定 | Assessment Center | 容易被当成 assessment center | 注明「视角交叉，不是 assessment center」 |
| 10 | 无偏见规则 | SIOP / 法规 | 没有写明 | 只评岗位相关；年龄 / 性别 / 婚育 / 籍贯 / 民族 / 宗教 / 健康不得降分 |

## 4. v2.0 的硬规则（Eval 必查）

1. 每维有 **结论 + 分数 + 证据等级（E1–E4）+ 简历原文引用**。
2. E2 封顶 72、E3 封顶 65；E4 不给分 → 待核实。
3. 待核实维不给分；综合分按已定档权重归一化，报**覆盖度**；覆盖度 <60% 不得「录用」。
4. 红线二值一票否决（不变）。
5. 有 **需求—供给匹配** 单列（不计分）。
6. 有 **成功标准**（岗位卡没写 → 先推 3 条暂定，标待核实）。

## 5. 来源

- O*NET Content Model — https://www.onetcenter.org/content.html
- O*NET Database 31.1 — https://www.onetcenter.org/database.html
- SHL UCF Guide — https://www.shl.com/assets/premium-content/shl-universal-competency-framework-ucf-guide.pdf
- Korn Ferry Success Profile / KFLA technical manual — https://www.kornferry.com/content/dam/kornferry/docs/article-migration//TQ-101-Dims-KFLA-Comp-Report-DEC-2017.pdf
- Korn Ferry Hay Guide Chart–Profile job evaluation — https://www.kornferry.com/content/dam/kornferry/docs/pdfs/job-evaluation.pdf
- Mercer IPE — https://www.mercer.com/zh-tw/solutions/talent-and-rewards/job-architecture/job-evaluation-ipe/
- SHRM BASK 2025 — https://www.shrm.org/content/dam/en/shrm/credentials/shrm-certification/shrm-certification-bask-2025.pdf
- OPM ECQs — https://www.opm.gov/policy-data-oversight/senior-executive-service/executive-core-qualifications/
- OPM Job Analysis — https://www.opm.gov/policy-data-oversight/assessment-and-selection/job-analysis/
- OPM Structured Interviews — https://www.opm.gov/policy-data-oversight/assessment-and-selection/structured-interviews/
- SIOP Principles (2018) — https://www.cambridge.org/core/journals/industrial-and-organizational-psychology/article/abs/principles-for-the-validation-and-use-of-personnel-selection-procedures/730C076329F88919D5C81C6E7D304FE2
- SIOP AI-based assessments (2023) — https://www.siop.org/Portals/84/SIOP%20Docs/Considerations%20and%20Recommendations%20for%20the%20Validation%20and%20Use%20of%20AI-Based%20Assessments%20for%20Employee%20Selection%20January%202023.pdf
- Schmidt & Hunter (1998) — https://doi.org/10.1037/0033-2909.124.2.262
- Sackett et al. (2022) — https://doi.org/10.1037/apl0000994
- Validity comparison table (Annual Review) — https://www.annualreviews.org/content/table/10.1146/annurev-orgpsych-020924-072127.t1
- NSW PSC predictive validity table — https://www.psc.nsw.gov.au/workforce-management/recruitment/recruitment-and-selection-guide/planning-a-recruitment-and-selection-approach/predictive-validity-of-assessment-methods
- Flanagan (1954) CIT — https://doi.org/10.1037/h0061470
- ISO 10667-1:2020 — https://www.iso.org/standard/74716.html
- Assessment Center Guidelines (2015) — https://doi.org/10.1177/0149206314567780
