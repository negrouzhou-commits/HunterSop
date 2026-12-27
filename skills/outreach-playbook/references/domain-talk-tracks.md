# 领域话术库（domain-talk-tracks）

> 来源：16Miku/Mapping-Skill 的 `references/talk-tracks.md` + `references/email-templates.md`（2026-12-27 调研）
> 状态：框架已迁移，原文待网络恢复后补全（clone 失败：github.com 连接超时）
> 定位：猎头触达话术的「领域深度」层——不是泛泛的「看机会吗」，而是「你在 X 方向做的 Y，我们在 Z 看到 A」

## 与 personalized-greeting 的分工

| 层 | 文件 | 用途 |
|---|---|---|
| **结构** | `personalized-greeting.md` | 四段式公式（称呼+硬信息+佐证+低压力提问） |
| **弹药** | 本文件 | 领域话术库 + technical_hook 原则——让「佐证」那一句有深度 |

## 核心原则：technical_hook 必须真实

Mapping-Skill 反复强调的质量门槛：**`{{technical_hook}}` 必须基于候选人真实论文/主页/项目/简历内容生成，不能空泛**。

Hunter 适配：
- ✅ 「看到您在省广做媒介策略总监，还在富润泰一做过副总经理统筹营销业务/产品/平台商业化，年度营收突破3亿」——具体到公司+职务+数字
- ❌ 「看到您背景很优秀，很契合这个岗位」——空泛，无 hook

## 话术库结构（每领域标准字段）

```
领域名称（中英对照）
├─ 4-6 条 talk track（内行人才听得懂的具体问题/现象）
├─ technical_hook 模板（基于候选人真实经历生成）
└─ email_template 占位符（{{candidate_name}} {{client_background}} {{job_title}} {{technical_hook}} {{talk_track_paragraph}}）
```

## 已迁移领域（Hunter 业务场景）

### AI + 媒体/内容（粤传媒案）

**talk tracks**：
- 「党媒/广电的 AI 内容生产现在做到哪一步了？是辅助写稿还是端到端生成？」
- 「融媒体平台的媒资管理和 AI 内容生产怎么打通？是同一套系统还是分开的？」
- 「AI 短剧/数字人直播在传媒行业的商业化模式是什么？是 ToB 工具还是 ToC 内容？」
- 「媒体 AI 产品的 P&L 怎么算？是按项目制还是订阅制？」
- 「党媒国企的 AI 采购流程和市场化公司有什么不同？」

**technical_hook 示例**：
- 「看到您在新华智云把智慧融媒、智能媒资做成事业部收入支柱」（高先生 C09）
- 「看到您在省广做媒介策略总监，还在富润泰一做过副总经理统筹营销业务/产品/平台商业化，年度营收突破3亿」（吴** C13）

### AI + 营销/广告（大厂媒体行业线）

**talk tracks**：
- 「巨量引擎/腾讯广告的媒体行业线现在怎么分？是按行业还是按产品线？」
- 「AI 在广告投放里的角色是辅助决策还是自动化执行？客户能感知到吗？」
- 「内容营销的 ROI 怎么算？是按曝光/点击/转化还是按品牌 lift？」
- 「AIGC 在广告素材生成里的落地率是多少？是批量生成还是人工精修？」

**technical_hook 示例**：
- 「看到您在阿里闲鱼做商业化负责人，管的是交易链路还是流量分发？」
- 「看到您在优酷做内容制片人/商业化营销负责人，内容采购和广告变现怎么平衡？」

### AI + 数据分析/用户运营

**talk tracks**：
- 「SQL/Python/Power BI 在营销分析里的分工是什么？哪些场景必须用 Python？」
- 「RFM 分层和 LTV 预测在 DTC 场景怎么落地？和传统 CRM 有什么区别？」
- 「生成式 AI 在消费者洞察里的应用边界是什么？能替代多少人工调研？」

**technical_hook 示例**：
- 「看到您把生成式AI应用于研究分析、消费者洞察、内容生产、知识管理、合规预审及工作流自动化」（吴** C13）

## 待补：Mapping-Skill 原文 22 个 AI/ML 领域

以下领域在 Mapping-Skill 原文里有完整 talk tracks，待网络恢复后补全：

| 领域 | 原文 talk tracks 示例（agent 调研报告摘录） |
|---|---|
| **RL** | reward signal 与 LLM 策略优化的匹配 / reward hacking 机理 / process reward model 设计 |
| **Embodiment** | LLM-based robot planning 多轮交互 RL / 低层 VLA Model 训练 / 2D→3D 视频转换 |
| **MLSys** | 异步训练 auto-scaler / inference time scaling 时代 GPU MFU / 多模态异构 workload Infra |
| **Multimodal** | 视觉-语言对齐的训练范式 / 多模态 RAG 的检索粒度 / 跨模态生成的可控性 |
| **Agent&RAG** | Agent 的工具调用可靠性 / RAG 的 chunk 策略 / 长上下文 vs RAG 的取舍 |

> 完整 22 领域列表见 `competitive-intel.md` §三。

## 使用纪律

1. **不做全员批量生成**：与 personalized-greeting 同纪律——只有明确指令点名/圈定对象才生成，且每人 1 条。
2. **talk track 必须真实**：基于候选人简历原文/公开材料，不编造其没做过的方向。
3. **call-to-action 统一**：「想和您聊聊这个机会？」而不是「看机会吗？」——后者逼对方当场表态。
4. **发送另受门禁**：候选池红线/口径问题未落定前只备不发，发送动作由人执行。
