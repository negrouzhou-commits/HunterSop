# HunterSop — 猎头 AI 工作流

一套给猎头用的 AI 招聘工作流：**轻量主控 + 专用 Skill 组合 + 案件档案（Case Memory）**。

不是"一个大智能体端到端"，也不是"散装 Skill 手动拼接"——主控只做编排与验收，内容生产交给专用 Skill，状态通过一份随单走的 Markdown 档案传递。

## 使用流程（用户旅程）

一个案件从接单到关闭，每步你只需说一句，主控会自动路由到对应 skill、并把产出写回案件档案：

| 你说 / 做 | 阶段 | 主控路由到 | 产出 |
|:--|:--|:--|:--|
| 「开始新案件」 | 启动 | 复制案件档案模板 | 案件档案 `案件档案_*.md` |
| 给一份 JD | ① 岗位分析 | `job-card-builder` | 岗位卡 + 搜索式 |
| 抓候选人简历 | ② 寻访 | Hunter Capture 插件 | 结构化候选人档案 |
| 「匹配这个人」 | ③ 人岗匹配 | `match-scorer` | 候选池：5 维打分 + 风险疑点 + 录用建议 |
| 「写个电话提纲」 | ④ 沟通纪要（前置） | recruiting-orchestrator 的 `references/hunter-interview-outline.md` | 猎头访谈提纲（30 分钟版，独立 .md） |
| 沟通完发录音/笔记 | ④ 沟通纪要 | `comm-note-structurer` | 动机 / 薪资 / 到岗 / 顾虑 |
| 「候选人要复试」 | ④ 复试辅导 | `interview-prep` | 复试辅导 brief |
| 「出推荐报告」 | ⑤ 推荐 | `hunter-recommendation-report` | 7 模块推荐报告 docx |
| 面试 / Offer / 入职中 | ⑥ 跟进 | 主控写跟进节点 | 案件档案「跟进节点」表格 |
| 案件关闭 | ⑦ 复盘 | 主控读档案复盘 | 复盘结论 |

**关键约定**：
- 每阶段产出是下阶段输入，靠案件档案传状态，**不重复问背景**；上游缺失先补上游，不越级。
- 人工决策点（沟通、录用、谈薪）保留人工，AI 只给弹药。
- 随时可说「继续 [客户] [岗位] 案件」，主控读档案判断到哪一步、下一步该做什么。

## Hunter Capture 插件（一键抓候选人）

把候选人网页一键抓成结构化档案。纯浏览器插件，**无需安装 Python / 服务 / 终端**。

- **安装（唯一一步）**：Chrome 打开 `chrome://extensions` → 右上角「开发者模式」→「加载已解压的扩展程序」→ 选本仓库的 `extension/` 文件夹。
- **使用**：
  - 有 Key：右键图标 → 「选项」填 Key → 打开候选人页 → 点图标 → 自动结构化 → 复制 / 下载 `.md`
  - 没 Key：点图标 → 自动复制「指令 + 原文」→ 粘贴到豆包 / 千问 / WorkBuddy

完整说明见 [`README-Hunter-Capture.md`](README-Hunter-Capture.md)。

## 架构

```
主控 recruiting-orchestrator（读档案 → 判断阶段 → 路由 → Eval → 写回）
  ├─ ① 岗位分析 + ② 搜索     → job-card-builder
  ├─ ③ 人岗匹配              → match-scorer（+ candidate-profile / resume-diagnosis-scorer）
  ├─ ④ 沟通纪要（前置）       → 访谈提纲模板（references/hunter-interview-outline.md）
  ├─ ④ 复试辅导 + 沟通纪要    → interview-prep / comm-note-structurer
  ├─ ⑤ 推荐报告              → hunter-recommendation-report
  └─ ⑥ 跟进 + ⑦ 复盘        → 案件档案表格 + prompt
```

## Skill 一览

| Skill | 阶段 | 说明 |
|:--|:--|:--|
| `recruiting-orchestrator` | 全程 | 主控：读档案 → 判断阶段 → 路由 → Eval → 写回 |
| `job-card-builder` | ①+② | JD → 岗位卡 + 搜索式（关键词/筛选器/公司定向/渠道优先级） |
| `match-scorer` | ③ | 简历 vs 岗位卡，5 维定性结论 + 风险疑点 + 录用建议 |
| `interview-prep` | ④ | 复试辅导：定制问题 + 露怯点 + 改进口径 |
| `comm-note-structurer` | ④ | 沟通 → 动机/薪资/到岗/顾虑 4 字段 + 原话摘录 |
| ↳ `hunter-interview-outline` | ④ 前置 | 猎头访谈提纲模板（recruiting-orchestrator/references）：30 分钟骨架 + 三道核验题 + 十条越界清单 |
| `hunter-recommendation-report` | ⑤ | 7 模块推荐报告 docx（待核实标红） |
| **可选** `candidate-profile` | ②/③ | 简历 → 结构化候选人档案（PDF / DOCX / 文本 / 网页） |
| **可选** `resume-diagnosis-scorer` | ③ | 简历量化诊断评分（四轴评分体系） |
| **可选** `sourcing-scout` | ② 前置 | 公开渠道寻访情报（公司定向 / 目标公司情报） |
| **可选** `skillpay-onboarding` | 工具 | SkillPay 商户购买与安装技能 / 订单履约 |

## 安装 Skill 工作流

**Claude Code**（其他客户端放对应 skills 目录）：

```bash
git clone git@github.com:negrouzhou-commits/HunterSop.git
mkdir -p ~/.claude/skills
cp -R HunterSop/skills/. ~/.claude/skills/
```

**运行环境**：`hunter-recommendation-report` 的 docx 渲染依赖 `python3` + `python-docx`；简历为 PDF 时需 `pypdf`（或平台自带读文件）。

> 本工作流 6 个核心 skill 覆盖全流程、自包含（无硬性外部 skill 依赖）；另附 4 个可选 skill：`candidate-profile`、`resume-diagnosis-scorer`、`sourcing-scout`、`skillpay-onboarding`。
>
> **质量检查**：`python3 scripts/skill_lint.py`、`python3 scripts/search_gate_check.py ...`、`ruff check .`（见 `ruff.toml`）→ 两份报告在 `docs/`。

## 目录结构

```
HunterSop/
├── README.md                 # 工作流说明（本文件）
├── README-Hunter-Capture.md  # Hunter Capture 工具说明
├── LICENSE
├── 案件档案模板.md
├── 猎头AI工作流SOP-落地版.md
├── skills/                   # 10 个 Skill 定义：6 核心 + 4 可选（复制到 ~/.claude/skills/ 使用）
│   ├── recruiting-orchestrator/
│   │   └── references/                # 案件档案模板、猎头访谈提纲模板
│   │       ├── case-memory-template.md
│   │       ├── hunter-interview-outline.md   # 猎头访谈提纲模板（阶段④前置）
│   │       └── examples/访谈提纲_江开莉_C19_2026-12-17.md   # 提纲实例
│   ├── job-card-builder/
│   ├── match-scorer/
│   ├── interview-prep/
│   ├── comm-note-structurer/
│   ├── hunter-recommendation-report/
│   ├── candidate-profile/               # 可选
│   ├── resume-diagnosis-scorer/         # 可选
│   ├── sourcing-scout/                  # 可选
│   └── skillpay-onboarding/             # 可选
├── ruff.toml                 # ruff：target py311 + 排除 vendor
├── docs/                     # skill / 代码质量报告（2026-12-24）
├── extension/                # Chrome MV3 插件（抓取当前页正文）
├── server/                   # 本地服务（Claude 结构化 → candidates/*.md）
├── scripts/                  # 安装/卸载后台服务等脚本
├── Hunter-Windows/           # Windows 分发版（含 install.bat）
├── setup.sh / start.sh       # 一键安装 / 启动
└── candidates/               # 档案输出目录（仅 .gitkeep 占位，产出不入库）
```

> Hunter Capture 插件：点图标 → 结构化（有 Key 调 LLM / 无 Key 复制给 AI）→ 复制 / 下载。详见 `README-Hunter-Capture.md`。`server/` 是可选的高级版（自动存 `candidates/`）。

## 合规红线

- 不批量爬取 BOSS/猎聘/脉脉/领英非公开信息。
- 不让 Agent 全自动代聊、代投，人工最终决策留痕。
- 候选人简历不传境外 LLM API。

## License

[MIT](LICENSE)
