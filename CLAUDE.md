# Hunter — 工作流约定

猎头 AI 招聘工具链：猎聘抓取（hunter-cli + Chrome 插件）→ 结构化 → 岗位卡 → 匹配 → 报告。案件状态走 `案件/案件档案_*.md`，待办走 `TaskNotes/Tasks/`。

> **人看的完整说明书在 [`Hunter-工作流手册.md`](Hunter-工作流手册.md)**（六阶段速查表、hlc 命令、开工清单）。本文件是给 Agent 读的约定，两份不要分叉：改了流程两份一起改。

## 招聘业务流（主流程）

一切招聘活先走 `recruiting-orchestrator`：读案件档案 → 判断阶段 → 路由到对应 skill → Eval 验收 → 写回档案。六阶段：①岗位分析 ②寻访抓取 ③人岗匹配 ④沟通/复试 ⑤推荐报告 ⑥跟进复盘。产出靠案件档案传递，人工决策点（沟通、录用、谈薪）不替代。

**本仓库 `skills/` 是招聘 skill 的唯一权威源**。项目级 `.claude/skills` 是指向 `skills/` 的软链，所以 Claude Code 在本目录工作时读的就是仓库这一份，改完**不用**再 `cp` 到 `~/.claude/skills/`。

## 跨 harness skill 接线（Claude Code ↔ DSH）

两边都能用同一套 skill，靠的是两处接线（已配好，断了门禁 4 会报）：

| 方向 | 机制 | 位置 |
|---|---|---|
| 招聘 skill → Claude Code | 项目级软链 `.claude/skills` → `skills/` | 仓库内，随仓库走 |
| Matt/pstack → DSH | `customSkillDirs` 挂插件缓存 | `~/.dsh/vendor-skills/` + profile 的 preset 覆盖 |
| 招聘 skill → DSH | 用户级拷贝 | `~/.dsh/skills/`（由 `skill_lint.py` 校验与仓库一致） |

```bash
bash scripts/sync_vendor_skills.sh   # 插件更新后重跑：重建 ~/.dsh/vendor-skills
node scripts/sync_dsh_preset.mjs     # 重生成 profile 的 preset 覆盖
```

**两条硬约束**（踩过才知道）：

- **DSH 里 pstack 的 `tdd`/`teach` 改名成了 `pstack-tdd`/`pstack-teach`**——Matt 和 pstack 有同名 skill，DSH 没有 namespace 机制，同名会先到先得。pstack 侧是实体拷贝（不是软链），改名只落在 DSH 副本上，不碰 Claude Code 的插件缓存。
- **不能用顶层 `id: skill-filesystem` 的 patch 加目录**——DSH web 界面里 Host 那行是 `disabled: true`，真正生效的是 agent preset 内部的那行，顶层 patch 改不到。必须整体覆盖 `preset-standard`/`preset-ptc`/`preset-cordis` 声明（见 `scripts/sync_dsh_preset.mjs`）。
- 出厂 preset 里的 `!!js` 表达式**不能用 YAML 库往返**（会被静默丢掉），所以生成脚本走文本级手术。


## 工程任务路由（改代码 / 写 skill / 调 hunter-cli / 调试脚本）

> 完整步骤序列见 [`Hunter-工作流手册.md`](Hunter-工作流手册.md) §4。

**日常只用两条流水线**：

- **内部接缝同样「先查能力再动手」（2026-12-30 三环案 4 起堵点总结）**：给工具喂数据前先读它的解析器（ids/文件名/格式约定，脚本头注释里写着）；为工具产文件前先 `ls` 一个真实样例。速查文档是提示不是事实——**运行时才是事实**。工具静默跳过（converted 0 / 空回执 / 退出码 0 的零产出）一律当失败处理。
- **数值口径以运行时为准，改口径必须当次全仓清旧值（2026-12-30 两周复盘确立，见 `docs/audit/retro-20261215-1230.md`）**：凡改 hlc 默认值/节奏/阈值/规则方向，同一次提交里必须 `grep -rn` 旧口径清完 CLAUDE.md、手册、`skills/`、README/INSTALL 再算完——12-29 审计修完 4 处旧间隔口径，12-30 v2 修订又在 SKILL 留下与终裁方向相反的 API 风险声明等 7 处；同类漂移两犯，已升 skill_lint check 7（doc-drift 红旗短语）机器拦截。历史性引用旧口径时改写措辞或用 en-dash，别让 lint 误当断言。
- **提交墙（2026-12-30 用户要求，hooks 实现；同日加 ruff 层）**：`git commit` / `git push` / `push_sop.py` 提交前自动跑三层质量检测——① py_compile 改动 .py ② **ruff 增量静态检查**（只查改动文件，规则 F/E9/B 抓真 bug 不抓风格；规则取向参考 mirdan 的 AI-slop/安全清单，依赖不引入）③ hunter-cli 全量单测，共 ~13s，红则 deny——`scripts/commit_quality_gate.py` + `.claude/settings.json`（本机 harness 配置，其他机器照脚本头注释配；ruff 装 hunter-cli/.venv）。

- **A 小改动（单会话）**：`/mattpocock-skills:grill-with-docs` → `/mattpocock-skills:implement` → `bash scripts/verify.sh`。
  `implement` **内部已经调了 tdd 和 code-review**，不用再单独敲；它最后会 commit。
- **C 自主跑**：`/pstack:poteto-mode` + 一句**可判定对错**的验收条件 → `bash scripts/verify.sh`。

**不用管这几个**（`code-review` 单独审分支时才手动敲；`to-spec` / `to-tickets` / `triage` / `wayfinder`
已在 2026-12-25 跑过 `/setup-matt-pocock-skills` 配好 issue tracker（Local markdown → `.scratch/`），
日常没有跨会话大活要拆工单，纪律 enforcement 已由 `verify.sh` + `skill_lint.py` + `search_gate_check.py` 承担）：
- 需求说不清：`/mattpocock-skills:grill-me`（嫌烦说「只问三个」）、`grill-with-docs`。
- **不知道用哪个**：`/mattpocock-skills:ask-matt`（路由器本身）。
- **bug 顽固/间歇/回归**：`/mattpocock-skills:diagnosing-bugs`（先逼出红灯反馈回路再修）。
- **防复发**：`/pstack:correct` 下沉成 lint/类型/测试，不靠重说。
- **修完想复盘**：`/mattpocock-skills:retro`（改的是 agent 的环境，不是代码）。

## 验收门禁（所有流水线的收尾，唯一真相源）

```bash
bash scripts/verify.sh              # 全部门禁；--quick 跳过需真实数据的项（macOS/Linux）
bash scripts/verify.sh --only tests # 单跑某一门禁（tests|lint|search|wiring|ids|offlimits）
python3 scripts/verify.py           # 跨平台版（Windows 原生用这个；参数同上）
```

- 门禁 1 `hunter-cli` 单元测试：`cd hunter-cli && ./.venv/bin/python -m unittest discover -s tests`
  （**注意：`.venv` 里没有 pytest，`pytest tests/` 会报 `No module named pytest`**）
- 门禁 2 skill 一致性 lint：`python3 scripts/skill_lint.py`（frontmatter / 死引用 / 跨文件契约 / 用户级一致性 / 硬编码他人路径 / doc-drift 红旗短语）
- 门禁 3 搜索回执闸门：`python3 scripts/search_gate_check.py candidates/_lists/<日期>_*hlc搜索*.json`
  （默认只校验当天回执；`VERIFY_DATE=YYYY-MM-DD` 可指定别的日期）
- 门禁 4 跨 harness skill 接线：`.claude/skills` 软链 + `~/.dsh/vendor-skills` + profile preset 覆盖 + sop 分发仓健康
- 门禁 5 细抓 id 契约：`python3 scripts/check_resume_ids_contract.py` + hlc wrapper 双入口 `--version` 冒烟（防自旋/坏链）
- 门禁 6 off-limits 禁挖：`python3 scripts/offlimits_check.py --case <档案>`（候选池 vs 案件档案「客户关联与禁挖名单」）

**规则**：写完代码自认为「好了」不算好，`verify.sh` 退出码 0 才算好。改坏了自己修，别让门禁替你将就。

## Matt / pstack 工具路由表（外部 skill 怎么选）

装好的两套（`~/.claude/plugins/`，自动更新，勿再装文件版）：
`mattpocock-skills@claude-plugins-official` v1.3.1（40 个）+ `pstack@cursor-plugins` v0.15.51（60 个）。

**调用名两边不同**：Claude Code 里有 namespace（`/mattpocock-skills:x`、`/pstack:x`）；DSH 里没有，
所以写成裸名字（`x`），且 pstack 的 `tdd`/`teach` 改名成了 `pstack-tdd`/`pstack-teach`。

| 场景 | 用哪个 | 说明 |
|---|---|---|
| 需求说不清 | `/mattpocock-skills:grill-me`（嫌烦说「只问三个」）、`grill-with-docs` | `grill-with-docs` 会写 GLOSSARY.md / ADR |
| 不知道用哪个 | `/mattpocock-skills:ask-matt` | 路由器本身 |
| 写代码 | `/mattpocock-skills:implement` | 内部带 tdd + code-review + commit |
| 选方案没把握 | `/pstack:architect` 出草图对比 | **`/pstack:arena` 在 hlc 场景别用**（并行跑真实搜索 = 烧风控配额） |
| 自主跑 + 验证 | `/pstack:poteto-mode` | **见下方 hlc 约束** |
| 多 agent 扇出 | `/pstack:swarm` | 限定 `environment: local`，只用于文档/解析类活 |
| bug 顽固/间歇/回归 | `/mattpocock-skills:diagnosing-bugs` | 先逼出红灯反馈回路再修 |
| 功能开发 TDD | `/mattpocock-skills:tdd` | 红绿重构 |
| bug 回归 TDD | `/pstack:tdd`（DSH 里是 `pstack-tdd`） | 写回归测试 |
| 防复发 | `/pstack:correct`（架构→类型→lint→测试→文档的顺序） | 同类错第 2 次出现才做 |
| 修完复盘 | `/mattpocock-skills:retro` | 改的是 agent 的环境，不是代码 |
| 建立证据机器 | `/pstack:create-verification-skill` | 目标产物：`.claude/skills/verify-hlc/` |
| 提交前清理 | `/pstack:unslop` | 去 AI 味 |

**关于 workflow-router**：不再另建 skill 文件。本文件（CLAUDE.md）就是路由权威层。

## hlc 并行约束（poteto-mode / swarm 必读）

`hlc` 是单机自动化，带 Chrome 持久 profile、24h 登录态、`state/risk.json` 风控熔断、默认 15s 搜索节流。
**任何并行 worker 跑 hlc 都是错的**：会撞登录态、撞熔断记录、撞节流。

- hlc 相关任务一律：单 worker + `environment: local` + 串行。
- 并行只用在**文档产出**（`candidates/` 批量解析、`岗位/` 批量建卡），这些不碰登录态。
- 云 worker（`environment: cloud`）读不到本地 `candidates/`，别派。

## LinkedIn 渠道工作流（2027-01-02 法本产研副总裁案定稿，用户两次确认）

**管道**：`l-search` 搜索 → 粗筛（A/B/C 组）→ `l-profile` 细抓（含 Contact info + details 子页）→ `linkedin_raw_to_txt.py` → `profile_runner_parallel` 结构化 → match-scorer 评分 → 合池（`pd151_assemble_pool` + 闸门 + off-limits）→ **录用/初试档全部自动双触达**：定制邮件（`candidate_email.py`，无配额）+ Connect 裸邀（`hlc l-connect`，浏览器元素点击）。

**触达配额账**（免费账号）：带备注邀请 **3/月**（CUSTOM_INVITE_LIMIT，一次性资源留手动）；裸邀 ~100/周；连接后站内消息无限；邮件走自有 SMTP 零平台限制。**带备注的 Connect 自动化永远不用**；**Voyager API 全冻结**（用户风控裁定，`--api-send` 旗标默认禁用仅明示指令）。

**LinkedIn 按钮工程三定律**（2027-01-02 全天调试教训，已固化 `hlc/l_greet.py`）：
1. 动作元素**不是 button 标签**（span/A/DIV）——选择器扫全元素 leaf/ownText，别只查 button；
2. 本人顶卡 Connect 的 aria-label = **"Invite <本人名> to connect"**，与推荐栏「Invite <别人>」同款——区分只比名字，**优先用 `componentkey^='ConnectButton'` 直选**（SDUI 语义键，含 state 与 memberId）；
3. icon+text 按钮须 **ownText 匹配**（childNodes 文本节点拼接），leaf-only 和 has-text 模糊匹配都会漏/错点。

**渠道事实**：邮箱默认人人可藏（设置→可见性→邮箱），Contact info 命中率低——**猎聘交叉搜才是联系方式主源**；3 度外无 Contact info 入口、Skills/Experience 区块不渲染（details 子页可补，2 度内）；界面语言中英漂移，按钮匹配必须双语。

## hlc 风控模式（2026-12-27 实证；2026-12-30 v2 修订，见 `decision-cards/D-20261230-01.md`）

**归因统一表述（2026-12-30 终审对齐，取代 12-27 单一归因）**：触发风控的是**批量机器模式与总量超限两个叠加因子**——12-27 事件以姿势组合指纹呈现（多公司+多标签+翻页），12-30 事件以总量超限呈现（34/71 次，姿势全程合规）；两层独立记账，谁超谁触发。规则：

- **agent_flag 解除后至少冷却半天**再恢复自动化，恢复第一天搜索轮次减半（一次 1–2 轮，中间插人工浏览打断机器模式）；
- **搜索姿势三参数（用户 2026-12-27 拍板；③ 已于 2026-12-30 终裁废除）**：① 公司数 ≤3 家/轮（6 家拆 2 轮）；② 职位词 ≤2 个/轮；③ **翻页按 12-24 硬闸门执行：count_dom≥30 / hint_pages 提示未尽 → 必须 `--pages 2~3`**（原「翻页 ≤1 页（30 卡够粗筛）」废除）。**轮次间隔不改**；
- **大厂定向拆单公司搜**（`--company 字节跳动` 一家一家），避免「5 家大厂 + 多职能词 + 翻页」组合指纹；
- **细抓本身安全**（最小间隔 30s + 随机补齐；不是固定 30–90s 区间），但与搜索共享账号总量，风控敏感期两者都停；
- **账号日总量分两档（台账 #8/#9；v2 修订 2026-12-30 终审）**：**风控敏感期**（触发验证码/锁定/agent_flag/账号异常后 **3 天内**）账号日访问合计 ≤25、搜索与大批细抓不叠加、大批细抓拆日（**已进机器层**：hlc 自动取 min(档位, 25)）；**常态日**走预算爬坡 20→30→40（**已进机器层**：`hlc budget 30` 升档，超档 hlc 硬停），升档条件=当档窗内 **≥2 个批量日（≥20 次/日）且零风控信号**，起点 **2027-01-04**（避开元旦基线失真）；**「80+」条款删除**（v2：业界基线 80–150 是真人节奏的容量，不是自动化通道的）。溢出量走**人工浏览+Hunter Capture 插件**通道（真人行为 L4 天然合规），`hlc activity --manual N` 记账，**人工用量计入总量闸门**。**执行前报数（#9 教训①，已进机器层）**：agent 启动任何平台操作前必须先跑 `hlc activity` 报「今日已用 N/当档 M」（含 hlc+人工分账），知情后才开始。**穿插降级为 bonus 非承重**：AI 只备场不驱动浏览器（驱动=agent_flag 触发行为，台账 #3）。**批量细抓默认页面模式，API 模式限单发补漏**（API 是无页面加载记录的孤立 XHR，L4 异常面更大）。
- **风控事件台账（2026-12-29 起，强制）**：凡遇验证码 / agent_flag / 账号异常 / 熔断 / 0 卡疑故障，**当次**在 `案件/风控事件台账.md` 追加一行（8 列全填：日期/场景/事件/触发前行为/平台表现/处置/教训）；同类事件第 2 次出现必须升级为规则（写进本节或代码门禁）。处置纪律速记：验证码→当日停+`risk --clear` 续跑（禁 restart daemon，丢 cookie）；agent_flag→全线停自动化（含 Safari 脚本），人工网页端+插件替代，解除仅「官网正常使用≥1天 + `--confirm-agent-flag`」；0 卡无风控特征→默认疑故障（先 `hlc risk`+`daemon status` 核验再下业务结论）。

## 命名空间（防撞名）

- `tdd`、`teach`、`code-review` 两边都有：功能 TDD 用 `/mattpocock-skills:tdd`，bug 回归用 `/pstack:tdd`；review 一律用内置 `/code-review`。
- Matt 的 skill 手动触发（`disable-model-invocation` 是设计不是缺陷）；pstack 60 个 skill 也要手打 `/pstack:<name>`，只有 `poteto-mode` 进门后自己路由。

## 禁区

- 不批量爬取 BOSS/猎聘/脉脉非公开信息。
- 候选人简历不传境外 LLM API。
- pstack 的 Multi-phase / Autopilot / Orchestrate 系列 playbook 跳过（面向团队+云机器）。
- `hlc` 新参数/新交互首次上生产前必须 `--pages 1` 小样冒烟（recruiting-orchestrator 门禁 5.5）。

## Agent skills

### Issue tracker

工单是 `.scratch/<feature>/` 下的本地 markdown（spec + `issues/NN-*.md`），`triage` 用 `Status:` 行记录状态。See `docs/agents/issue-tracker.md`.

### Triage labels

五个 canonical 角色直接映射为 `Status:` 值（`needs-triage` / `needs-info` / `ready-for-agent` / `ready-for-human` / `wontfix`）。See `docs/agents/triage-labels.md`.

### Domain docs

Single-context：`GLOSSARY.md` + `docs/adr/` 在仓库根懒创建。See `docs/agents/domain.md`.
