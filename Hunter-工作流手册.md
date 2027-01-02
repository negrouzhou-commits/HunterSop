# Hunter 工作流手册

> 一份照着跑的说明书。给「人 + Agent」一起看：人负责决策，Agent 负责取证和产出。
>
> 写于 2026-12-25。配套：`CLAUDE.md`（机器读的约定）、`scripts/verify.sh`（收尾门禁，macOS/Linux）与 `scripts/verify.py`（Windows 等无 bash 环境用，同一套六门禁）。

---

## 0. 一句话

**招聘业务走 `recruiting-orchestrator`；改代码走 Matt/pstack；两条线收尾都跑 `verify.sh`。**

---

## 1. 开工前：先判断「这是哪条线」

任何任务进来，先问自己一句：**这活是产业务产物，还是改代码？**

| 线 | 判断依据 | 入口 |
|:--|:--|:--|
| **A 招聘业务线** | 跟案子、客户、候选人有关 | `recruiting-orchestrator`（它自己会路由） |
| **B 工程线** | 改 `hunter-cli/`、`scripts/`、`server/`、写 skill、调 hlc、调试 | 见 §4 路由表 |
| **C 混合** | 「这个案子要加个字段」「搜索策略要自动化」 | **先 A 后 B**：A 定清楚要什么，B 实现，跑 `verify.sh` 收尾 |

**最常见的错**：拿工程线的工具（poteto-mode / swarm）去跑业务线，或者拿业务线的 skill 去改代码。

---

## 2. A 线：招聘业务（主流程）

### 2.1 唯一入口

一切招聘活 → **`recruiting-orchestrator`**。它自己读案件档案判断阶段、路由对应 skill、Eval 验收、写回档案。

**不要自己挑 skill 直接调。** 档案里缺什么它比你清楚。

```
案件/案件档案_<客户>_<岗位>_<日期>.md   ← 状态在这
        ↓
recruiting-orchestrator  读档案 → 判阶段 → 路由 → Eval → 写回
        ↓
   六阶段：①岗位分析 ②寻访抓取 ③人岗匹配 ④沟通复试 ⑤推荐报告 ⑥跟进复盘
```

### 2.2 六阶段速查（看档案缺什么 → 调什么）

| 档案状态 | 阶段 | 调 | 关键门禁 |
|:--|:--|:--|:--|
| 无档案 | 启动 | 复制 `references/case-memory-template.md` | 档案 9 节结构齐全 |
| 有客户与岗位，缺岗位卡 | ① | `job-card-builder` | 能力权重合计 = 100%；红线二值判定 |
| **岗位卡完成，首次搜索前** | ①→② | **`search-strategist`** | **计划未经你确认，不开跑** |
| 有岗位卡，开始寻访 | ② | `sourcing-scout`（可选）→ `candidate-profile` | 粗筛默认排除体制内监管编制 |
| 有结构化档案，缺候选池 | ③ | `match-scorer` | `match_gate_check.py` 有 FAIL 先修再写回 |
| 细抓完成，要招呼语 | ③ | `outreach-playbook` | **只备不发**，口径未落定不发送 |
| 候选人要复试 | ④ | `interview-prep` | — |
| 要打电话 | ④ | `recruiting-orchestrator` 出访谈提纲 → `comm-note-structurer` | 纪要 4 字段 + 原话摘录 |
| 决定推荐 | ⑤ | `hunter-recommendation-report` | 待核实项自动标红 |
| 面试/Offer/入职中 | ⑥ | 无需 skill，直接写档案 | 人工决策，AI 只备弹药 |
| 案件关闭 | ⑦ | 无需 skill + **`search-strategist` Step 5 策略 Eval** | 五指标回填案例库 |

### 2.3 三条不能破的红线

**① 平台候选人必须带稳定句柄**
凡来自猎聘的候选人（进池、粗筛细抓定位、待定挂起），档案条目里必须有 `res_id_encode` 或详情 URL。
URL 的会话参数当天就失效；**id 也会隔数周被平台轮换作废**（2027-01-02 绵阳副总案实测：12 月句柄两周后开页全报「简历编号异常」壳页）。
隔周续办先取 1 人试开验证句柄活性；作废则公司框定向搜新卡（`--company` ≤3 家/轮）按姓名+公司匹配回填，勿拿旧句柄硬开。
**没有句柄 = 隔天续办得重搜；句柄过期 = 又得重搜。**

**② 红线只做二值判定**
岗位卡「红线」只判「过 / 不过」，任一不过即淘汰。**不许揉进 5 维连续分蒙混。** 「待核实」不是「过」，必须挂核实动作 + 截止时间。

**③ 前三个推荐被否，必须追真实原因**
每次客户否掉都问：技能不足 / 级别不符 / 风格不对？回填进岗位卡与搜索式。
**跳过这步，推到第四五个还在原地打转。**

### 2.4 人工决策点（Agent 不许代做）

沟通、录用、谈薪 —— **AI 只给弹药，不代替人执行**。弹药生产在 `outreach-playbook`。

---

## 3. hlc 命令速查（真要跑的时候）

`hlc` 已全局安装（`/opt/homebrew/bin/hlc`），任意目录可用。仓库内入口是 `hunter-cli/bin/hlc`。

```bash
hlc login                    # 扫码登录一次（已登录则复用；24h 内交互式登录上限 3 次）
hlc search "关键词" --json --pages 2~3
hlc search --company 深南电路 --company 胜宏科技 --pages 2   # 公司定向：多公司一次搜
hlc search --job 渠道总监 --job 社群运营 --pages 2           # 职位名称框（比关键词框精准一个量级）
hlc resume "<简历详情页URL>" --json
hlc greet <resume_id> --message "..."   # 打开沟通框，只填不发（发送键留给人）
hlc resume <姓名 公司>       # 语义寻址细抓（首选：命令行零随机字符，hlc 从底稿解析编号）
hlc tabs                     # 枚举常驻浏览器已开简历标签（零配额；开页前先查防重复烧配额）
hlc closetab <res_id>        # 关掉 <62 分候选人的常驻标签页
hlc risk --json              # 查熔断状态；核验后 hlc risk --clear
```

**筛选器**：`--city`（多选逗号分隔）、`--years`、`--edu`。
**匹配逻辑**：`--match all`（默认 AND）/ `any`（OR）。**职位范围**：`--range all|present|past`。

### LinkedIn 渠道（`--platform linkedin` / `l-*` 命令，2027-01-02 法本案定稿）

```bash
hlc l-search "PDT" --past-company 华为 --pages 3   # 人搜（公司 URN 需在 config/hlinkedin.json 建映射，如 华为=3014）
hlc l-profile "姓名 公司"                          # 细抓（含 Contact info 邮箱 + details 子页全量，raw 自动落盘）
hlc l-connect "姓名 公司"                          # 浏览器裸邀（不带备注，不烧 3/月 配额；componentkey 直选）
hlc l-greet "姓名 公司" --message "..."            # Message 弹层填话术（对非连接=InMail 付费墙，基本用不上）
```

**标准管道**：搜索 → 粗筛 → 细抓 → `linkedin_raw_to_txt.py` → 结构化 → 评分 → 合池 → **录用/初试档全部双触达（定制邮件 + l-connect 裸邀）**。

**配额账（免费账号）**：带备注邀请 **3/月**（留给最高价值手动）；裸邀 ~100/周；连接后消息无限；邮件（自有 SMTP）零平台限制。**API 冻结**（`--api-send` 仅用户明示）。

**三条铁律（踩了一整天换来的）**：① LinkedIn 动作按钮不是 button 标签（span/A），用 `componentkey` 直选；② 本人按钮 aria-label 是 "Invite 自己 to connect"，和推荐栏同款，只比名字区分；③ 弹窗发送键是 icon+text，ownText 匹配。

**搜索前强制自检**（2026-12-23 天杰经理案教训）：
- `--pages 2~3` —— 只抓第 1 页不算跑过。默认 1 页 = 30 卡；`count_dom ≥30` 或 `hint_pages` 说「还有」必须翻页。**每多翻一页计入每日量控。**
- `--company` —— 公司定向必须真跑多公司组合搜，不能拿「公司名 + 渠道」关键词框逐家搜。
- **旧案档案里的搜索记录是历史快照，不是当前用法。** 以 `hlc search --help` 和本文为准。

**编号纪律（2027-01-01 机器层）**：Agent 用语义地址（姓名+公司）调 resume/greet/l-profile，24 位编号由 hlc 从底稿机器解析；裸编号被闸门校验（不在底稿=拒收，`--allow-unknown-rid` 记账逃生）；批量脚本 >20 人自动抓完即关、≤20 人默认保留复看。

**细抓并发**（151 人串行 3h → 并发 ~20min；跨平台 2026-12-28 起）：
```bash
python3 scripts/resume_batch_parallel.py <ids文件> <并发≤3> <前缀>   # Windows 用 py -3
```
N worker 取模分片、启动错峰、每 worker 独立随机间隔 10–15s（外层兜底，hlc 内部 ≥30s 节奏为主）、断点续跑 + 三校验 + STOP 文件风控联动。

**风控熔断**：`state/risk.json` 记录本地停止，人工核验后 `hlc risk --clear`。

**搜索模式风控（2026-12-27 粤传媒案实证）**：触发验证码的不是「频率过快」，是**批量寻访模式**——短时间内连续多轮 `--company` 多公司定向 + `--job` 多标签 + `--pages 2~3` 翻页，平台看到的是「非正常用户行为」而非「量超了」。教训：
- **agent_flag 解除后至少冷却半天**再恢复自动化，且恢复第一天搜索轮次减半（一次 1–2 轮公司定向，中间插人工浏览打断机器模式）；
- **搜索姿势三参数（用户 2026-12-27 拍板；③ 已于 2026-12-30 终裁废除）**：① 公司数 ≤3 家/轮（6 家拆 2 轮）；② 职位词 ≤2 个/轮（4 个职能词改 2 个核心词，如「产品 总监」）；③ **翻页按 12-24 硬闸门执行：count_dom≥30 / hint_pages 提示未尽 → 必须 `--pages 2~3`**（原「翻页 ≤1 页（30 卡够粗筛，不够再补搜）」废除）。**轮次间隔不改**（保持现有节奏）；
- **大厂定向拆单公司搜**：`--company 字节跳动` 一家一家来，避免「5 家大厂 + 3 个职能词 + 翻页」的组合指纹；
- **细抓本身安全**（最小间隔 30s + 随机补齐；不是固定 30–90s 区间），但与搜索共享 `today_activity.json` 账号总量，风控敏感期两者都停；
- **账号日总量分两档（台账 #8/#9；2026-12-30 晚 v2 终审，见 `decision-cards/D-20261230-01.md`）**：**风控敏感期**（验证码/agent_flag/账号异常后 **3 天内**）账号日访问合计 ≤25、搜索与大批细抓不叠加、大批细抓拆日；**常态日**走预算爬坡 20→30→40（**已进机器层**：超档 hlc 硬停，`hlc budget` 查/设档，升档须当档窗内 ≥2 个批量日且零风控信号，起点 2027-01-04）。归因统一为**双因子叠加**：批量机器模式（姿势指纹）与总量超限独立记账，谁超谁触发——不再单归因「模式」或「量」。溢出量走**人工浏览+Hunter Capture 插件**通道（`hlc activity --manual N` 记账，人工用量计入总量闸门）。执行前报数：`hlc activity` 一跑即得「今日已用 N/当档 M」。`max_daily_activity=150` 维持最终硬顶。

---

## 4. B 线：工程任务

### 4.0 你实际只用两条流水线

**A（小改动）** 和 **C（自主跑）**。下面 §4.1 只讲这两条。

**下面这几条暂时不用管**（列出来是让你知道它们存在，不是让你现在去搭）：

| Skill | 用途 | 状态 |
|:--|:--|:--|
| `to-spec` / `to-tickets` | 跨会话大活拆工单 | **已配好**（2026-12-25 跑过 setup，tracker = Local markdown → `.scratch/`） |
| `code-review` | 双轴审查（规范+spec） | 同上 |
| `triage` | 处理外部来的 issue | 同上 |
| `wayfinder` | 巨型模糊项目 | 同上 |

**setup 状态**（2026-12-25 已跑 `/setup-matt-pocock-skills`）：
issue tracker = **Local markdown**，工单落 `.scratch/<feature>/spec.md` + `.scratch/<feature>/issues/NN-*.md`；
triage 标签用默认五个，写进每个 issue 文件的 `Status:` 行；domain docs = single-context（`GLOSSARY.md` + `docs/adr/` 根目录懒创建）。
配置文件在 `docs/agents/{issue-tracker,triage-labels,domain}.md`，`CLAUDE.md` 的 `## Agent skills` 段有索引。

**为什么日常不主动用它们**：日常没有「跨会话、要拆工单」的大活，
而纪律 enforcement 已经有 `scripts/verify.sh` 六条门禁 + `skill_lint.py` + `search_gate_check.py` 在做，
**功能上重叠**。真出现「一个活要跨 3 个以上 session、多文件、得拆成可独立验收的工单」的时候再用。

### 4.1 流水线选择

| 规模 | 流水线 | 步骤 |
|:--|:--|:--|
| 单会话能做完 | **A：小改动** | `grill-with-docs` → `implement` → `verify.sh` |
| 「跑起来才算数」 | **C：自主跑** | 一句可判定的验收条件 → `poteto-mode` → `verify.sh` |
| bug 顽固、间歇性、回归 | **E：诊断** | `diagnosing-bugs`（先逼出红灯反馈回路）→ `retro` |

**别硬上 spec/tickets** —— 那套现在用不了，而且日常也不需要。

### 4.2 完整步骤序列（照着敲）

#### 流水线 A —— 单会话小改动

```
1. /mattpocock-skills:grill-with-docs     问清需求（它会同时建 GLOSSARY.md / ADR）
2. /mattpocock-skills:implement             干活 —— 内部自动走 tdd + code-review + commit
3. bash scripts/verify.sh                   收尾门禁
```

**注意：`implement` 内部已经调了 `tdd` 和 `code-review`，你不用再单独敲。**
它最后会 commit 到当前分支。

**你不需要单独敲 `/code-review`** —— `implement` 会调。但如果你想**单独**审一个已有的分支或 PR，
再单独敲 `/mattpocock-skills:code-review <固定点>`（固定点可以是 commit SHA、分支名、`main`）。
它会开两个并行 sub-agent 分别审「规范轴」和「spec 轴」，互不污染上下文。

#### 流水线 C —— 自主跑 + 验证

```
1. 写一句「可判定对错」的验收条件
   例：python3 scripts/pd151_postprocess.py --check 输出与改前一致
       且 cd hunter-cli && ./.venv/bin/python -m unittest discover -s tests 全绿
2. /pstack:poteto-mode                      自主规划 → 委派 → 跑真实应用 → 验证
3. bash scripts/verify.sh                   收尾门禁
```

**验收条件必须机器能判**。写成「搜索质量变好」不行，写成「3 个回执的 `pages_fetched` 都 ≥2」才行。

### 4.3 工具路由表（只列日常用得到的）

**调用名两边不同**：Claude Code 有 namespace（`/mattpocock-skills:x`、`/pstack:x`）；DSH 里是裸名字（`x`）。

| 场景 | 用哪个 |
|:--|:--|
| 需求说不清 | `grill-me`（嫌烦说「只问三个」）、`grill-with-docs`（会写文档） |
| 写代码 | `implement`（内部带 tdd + code-review） |
| 自主跑 + 验证 | `poteto-mode` |
| bug 顽固 / 间歇 / 回归 | `diagnosing-bugs` |
| 防复发 | `correct`（架构→类型→lint→测试→文档） |
| 建自动验证 skill | `create-verification-skill` |
| 选方案没把握 | `architect`（出草图对比） |
| 多 agent 扇出（只用于文档产出） | `swarm` |
| 提交前清理 | `unslop`（去 AI 味）、`no-comments` |
| 功能开发 TDD | `tdd`（Matt 版，红绿重构） |
| bug 回归 TDD | `pstack-tdd`（DSH 里叫这个） |

**不知道用哪个就先问 `ask-matt`** —— 它是 Matt 自带的路由器（38 个 skill 的索引）。

### 4.4 hlc 并行约束（poteto-mode / swarm 必读）

`hlc` 是单机自动化，带 Chrome 持久 profile、24h 登录态、`state/risk.json` 风控熔断、默认 15s 搜索节流。
**任何并行 worker 跑 hlc 都是错的**：撞登录态、撞熔断记录、撞节流。

- hlc 相关任务：**单 worker + `environment: local` + 串行**。
- 并行只用在**文档产出**（批量解析简历、批量建岗位卡）——这些不碰登录态。
- **云 worker（`environment: cloud`）读不到本地 `candidates/`，别派。**
- **`arena` 在 hlc 场景别用** —— 并行跑真实搜索 = 烧风控配额。

---

## 5. 收尾：verify.sh（唯一真相源）

```bash
bash scripts/verify.sh              # 全部门禁
bash scripts/verify.sh --quick      # 跳过需真实数据的项
bash scripts/verify.sh --only tests # 单跑某一项（tests|lint|search|wiring|ids|offlimits）
```

| 门禁 | 检查什么 | 失败意味着 |
|:--|:--|:--|
| 1 tests | `hunter-cli` 单元测试（`unittest discover`，**不是 pytest**） | 代码改坏了 |
| 2 lint | skill frontmatter / 死引用 / 跨文件契约 / 用户级一致性 / 硬编码他人路径 / **doc-drift 红旗短语** | skill 坏了、不同步或口径漂移 |
| 3 search | 当天 `hlc search` 回执：翻页够不够、有没有停在验证码页、公司定向带没带 | **搜索质量不合格，要重搜** |
| 4 wiring | `.claude/skills` 软链 + DSH vendor + profile preset 覆盖 + sop 分发仓健康 | 跨 harness 接线断了 |
| 5 ids | 细抓 id 契约（行格式/序号纯数字）+ hlc wrapper 双入口 `--version` 冒烟 | ids 契约断裂 / wrapper 自旋 |
| 6 offlimits | 候选池现职 vs 案件档案「客户关联与禁挖名单」 | 池里有命中禁挖名单未摘牌的人 |

**规则：写完代码自认为「好了」不算好，`verify.sh` 退出码 0 才算好。**

门禁 3 报 FAIL 不是误报 —— 它指的是「这轮搜索白跑了/没翻页」，修复动作是 `--pages 2~3` 重搜。

---

## 6. 每日开工清单

```
□ 今天的活是业务线还是工程线？
□ 业务线 → 先开 recruiting-orchestrator，让它读档案判阶段
□ 要跑 hlc 搜索 → 先想好 --pages 和 --company 组合，别照抄旧案
□ 工程线 → 单会话能做完？(A) 还是「跑起来才算数」？(C)
□ 工程线 → 要用 to-spec/to-tickets/code-review 吗？→ 已配好但日常不主动用（见 §4.0）
□ 收尾 → bash scripts/verify.sh
```

---

## 7. 待办与案件档案的关系

- **案件状态** → `案件/案件档案_*.md`（9 节结构，见 `skills/recruiting-orchestrator/references/case-memory-template.md`）
- **待办** → `TaskNotes/Tasks/*.md`（YAML frontmatter + `projects:` 双向链回案件档案）
- **候选人档案** → `candidates/*.md`（`candidate-profile` 结构化产出）
- **岗位卡** → `岗位/`（`job-card-builder` 产出）
- **搜索底稿** → `candidates/_lists/`（备份用，**不能当唯一真相源**，档案要能独立定位到人）

---

## 8. 环境与接线（出问题时查这里）

| 东西 | 在哪 | 出问题怎么修 |
|:--|:--|:--|
| 招聘 skill 权威源 | 仓库 `skills/` | 改这里，Claude Code 通过 `.claude/skills` 软链读同一份 |
| Claude Code 的 Matt/pstack | `~/.claude/plugins/cache/` | 插件自动更新；更新后跑两条 sync |
| DSH 的 Matt/pstack | `~/.dsh/vendor-skills/` | `bash scripts/sync_vendor_skills.sh` |
| DSH profile 配置 | `~/.dsh/profiles/web/cordis.patch.yml` | `node scripts/sync_dsh_preset.mjs` |
| DSH 的招聘 skill | `~/.dsh/skills/`（用户级拷贝） | `skill_lint.py` 校验与仓库一致 |

**两个硬约束**（踩过才知道）：

- DSH 里 pstack 的 `tdd`/`teach` 改名成了 `pstack-tdd`/`pstack-teach` —— DSH 没有 namespace，同名先到先得。
- 不能用顶层 `id: skill-filesystem` 的 patch 加目录 —— DSH web 界面里 Host 那行是 `disabled: true`，真正生效的是 agent preset 内部的那行，必须整体覆盖 preset 声明。

---

## 9. 禁区

- 不批量爬取 BOSS / 猎聘 / 脉脉非公开信息。
- 候选人简历不传境外 LLM API。
- pstack 的 Multi-phase / Autopilot / Orchestrate 系列跳过（面向团队 + 云机器）。
- `hlc` 新参数 / 新交互首次上生产前必须 `--pages 1` 小样冒烟。
