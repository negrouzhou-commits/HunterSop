---
name: recruiting-orchestrator
description: 猎头招聘流程主控 skill。负责「读案件档案 → 判断阶段 → 路由到对应 skill → Eval 验收 → 写回档案」的四步门禁，串联六阶段 SOP 的专用 skill，本身不生产内容、只做编排。当用户要开始新案件、继续某个客户或岗位的案件、看这个案件到哪一步了、问下一步做什么、走招聘流程、写访谈提纲、电话沟通提纲、要触达话术或候选人异议口径或候选人初访提纲时使用。
license: MIT
compatibility: 纯文档处理，需 python3 运行 match_gate_check.py 做阶段③验收；可选调用 hunter-cli 与浏览器插件。
allowed-tools: Read Write Edit Bash Glob Grep
metadata:
  version: "1.0.0"
---

# 招聘流程主控（recruiting-orchestrator）

> 定位：**轻量主控**，只做编排、不生产内容；内容生产交给各专用 skill。
> 四步门禁：读档案 → 路由 → Eval → 写回。

## 四步门禁（每次调度前后执行）

1. **读档案**：定位案件档案 `案件档案_[客户简称]_[岗位简称]_[日期].md`，看已有/缺什么字段。**同时检查 `candidates/_lists/` 是否有「未粗筛」清单**（档案「搜索迭代」或候选池未引用、且晚于上次粗筛时间的文件）：有 → 优先路由粗筛（拿岗位卡红线逐人判「细抓/跳过 + 一句理由」，写回档案并提示用户回平台细抓哪些人）；无 → 正常路由。
2. **路由**：按下方路由表判断当前阶段，调对应 skill（或提示该做的动作）。
3. **Eval 验收**：对照各 skill 的 Eval 逐条检查，不通过即驳回重做。**阶段③ 强制对 match-scorer 验收**：每维结论是否挂简历原文引用（逐字可核）、是否有证据等级（E1–E4）与置信度、覆盖度是否给、硬门槛是否逐条「过/不过/待核实」并标 severity（blocking 不过即淘汰）、三角判定做没做、需求—供给匹配是否单列、面试追问给没给、触达分级给没给——缺一项即驳回，禁止把红线揉进连续分蒙混。**跑 `python3 skills/match-scorer/scripts/match_gate_check.py <候选池.md>`，有 FAIL 先修再写回**（引文对不上 = withhold，不许给分）。**池 off-limits 校验（2026-12-30 确立，与 match_gate_check 并列）**：候选池合并后/触达前跑 `python3 scripts/offlimits_check.py --case <案件档案>`（自动配对 `candidates/_lists/` 下候选池）——现职公司命中「客户关联与禁挖名单」且无「禁挖摘牌」标注 = Eval 直接判驳：命中条目摘出触达序列（档案 §4 + 池底稿双标注）后才放行；verify.sh / verify.py 门禁 6 常态化兜底。
4. **写回档案**：把产出写回对应字段，标时间戳；提示下一步。

## 路由表（六阶段 → skill）

| 判断（看档案） | 阶段 | 调什么 |
|:--|:--|:--|
| 无档案 / 用户说「开始新案件」 | 启动 | 复制 `references/case-memory-template.md` 建新档案 |
| 有客户与岗位，缺岗位卡 | ① 岗位分析 | `job-card-builder` |
| **岗位卡完成，首次搜索前** | ①→② 搜索策略设计（强制门禁） | **`search-strategist`**：拿岗位卡红线对照猎聘筛选器能力表，产出逐轮搜索计划（每轮框组合/开关取舍/预期跳过率/配额预算）写回档案 §3 顶部，**经用户确认后才开跑**；每轮回填实际卡数/跳过率，>60% 且超预期必须换姿势，禁止原样重跑；复盘（阶段⑦）时对策略本身做五指标 Eval 回填案例库（2026-12-25 车泰斗案 73% 跳过率确立） |
| 有岗位卡/搜索式，开始寻访 | ② 寻访抓取 | 前置可选：`sourcing-scout` — **默认模式 A 轻量情报包**（四类公开信号，写回档案 §3「搜索迭代」）；**模式 B 完整 Mapping（MECE 企业池 + 组织架构图 + 四象限 + 市场覆盖度 Eval E1–E7 + 止损）仅在用户明确指令 / 长线季度刷新 / 公开池扫透后用户确认扩池时启动**（写回 §3「对口企业 Mapping」vN，只产名单与动作、不代跑平台，规范见 `sourcing-scout/references/mapping-framework.md`）；然后 Hunter Capture 插件抓简历 + `candidate-profile` 结构化 → `candidates/*.md`；搜索结果列表页用插件「列表粗筛」一键存 `candidates/_lists/`，粗筛判断交回本流程。**粗筛默认排除体制内监管编制**（证监局/银保监/公务员——除非岗位为高管级，2026-12-20 确立）。**细抓默认=粗筛 A 组全量，不做最优停止**（数量优先；配额用多城合并与跨案预算解决，不从细抓省）。**2026-12-25 用户拍板两条更新**：① **细抓减量**——红线在卡面已「明确冲突」者不细抓（例：英语红线，全部经历纯国内+语言线索零 → 归「挂起/电话预筛」；减量条件只能是**明确冲突**，「线索不足」仍细抓，沉默不是失败）；② **细抓并发**——用 `python3 scripts/resume_batch_parallel.py <ids文件> <并发≤3> <前缀> [--api]`（跨平台，2026-12-28 起；Windows 用 `py -3`）：N worker 取模分片、启动错峰、**每 worker 独立随机间隔 10–15s（无规律指纹）**、断点续跑+三校验+STOP 文件风控联动；151 人串行 3h → 并发 ~20min。**2026-12-26 新增 API 模式**：`hlc resume --api` 直接调 `resume-view` 接口拿 JSON（不开页面、零渲染、零滚动）；**v2 终裁（D-20261230-01 规则④）：API 是「自称在简历页但无页面加载与停留记录」的孤立 XHR，L4 异常面比页面模式更大——批量细抓默认页面模式，API 只限单发补漏**；失败自动回退页面模式。**细抓节奏（2026-12-26 确立）**：`hlc resume` 自带 `resume_pace.json`——最小间隔 30s+随机补齐 + 每日 150 上限 + 验证码冷却（账号日总量走 activity 分档闸门：敏感期 ≤25 / 常态爬坡档，和 search/greet 共享 `today_activity.json`，详见「风控节奏总览」）；`hlc greet` 同理（`greet_pace.json`：120-300s 间隔 + 每日 50 上限）。**禁止 `--force` 跳过这些节奏**，风控看的是账号维度总量。`hlc resume` 页面模式**默认保持打开**（驻留+滚动拟真）；`hlc search` 结果页默认抓完即关，需人工复看加 `--keep-open` 留页（2026-12-20 上线） |
| 有结构化档案，缺候选池 | ③ 人岗匹配 | `match-scorer`（**必须真调 skill：硬门槛 gate（过/不过/待核实 + severity）+ 5 维挂原文引用 + 证据等级 E1–E4 + 置信度 + 覆盖度 + 三角判定 + 需求—供给匹配 + 面试追问，禁止自创口径批量快打分**）；**细抓后不默认生成个性化招呼语**：逐人个性化版仅在用户明确指令后，按 `outreach-playbook/references/personalized-greeting.md` 四段式对指定对象生成（A 级优先，C 级只用 §2 岗位卡通用版；不做全员并行，2026-12-27 用户纠正），存档案 §3「触达弹药」节。发送另受门禁：候选池红线/口径问题未落定前只备不发（2026-12-19 绵阳科创投案确立）。**评分后清页规则：综合匹配分 <62 → `hlc closetab <res_id>` 自动关闭其常驻标签页；≥62 页面常驻**——Chrome 标签页=人工触达工作台，屏幕即池子（2026-12-20 确立）。**滚动批次流（2026-12-27 固化）**：细抓进行中即并行推进结构化与评分——命令序列见「滚动批次流命令速查」节（convert_raw_to_txt → profile_runner_parallel --workers 4 → build_match_manifest 自动打印 sub-agent prompt → Agent 工具派批 → pd151_assemble_pool 合并 → match_gate_check 校验）；**岗位卡必须先锁死再开细抓**；**批次 ≥10 人/批**，别逐人开会话（rubric 理解会漂移） |
| 有候选池，候选人要复试 | ④ 复试辅导 | `interview-prep` |
| **用户明确指令给指定候选人写个性化招呼语** / 触达中要话术口径（招呼后跟进、砍价、截胡、不回复、锁意向、报价） | ④ 触达沟通 | `outreach-playbook`（**仅指定对象的个性化招呼语四段式** + 异议口径库 + 意向锁定 + 漏斗回填；通话后仍走 `comm-note-structurer`） |
| 候选池里有人要打电话 / 用户要「提纲」 | ④ 沟通纪要（前置） | 读 `references/hunter-interview-outline.md` 出《访谈提纲》→ 通话后走 `comm-note-structurer` |
| 有沟通记录，缺沟通纪要 | ④ 沟通纪要 | `comm-note-structurer` |
| 决定推荐 | ⑤ 推荐报告 | `hunter-recommendation-report` |
| 面试 / Offer / 入职中 | ⑥ 跟进 | 直接写档案「跟进节点」表格（无需 skill） |
| 案件关闭 | ⑦ 复盘 | 读档案生成复盘（无需 skill）；追加「前 3 推荐被否真实原因 → 回填搜索式」；**强制跑 `search-strategist` Step 5 策略 Eval**（五指标：跳过率/信噪比/配额效率/漏网/预期达成 → 回填 `search-strategist/references/strategy-cases.md` 一行，AI 自助无人工环节） |

## 关键原则
- 每阶段输出是下阶段输入，信息必须传递，**禁止重复问用户背景**。
- 上游产出缺失 → 先补上游，不越级。
- 人工决策点（沟通、录用、谈薪）保留人工，AI 只给弹药（弹药生产见 `outreach-playbook`：个性化招呼语 / 口径库 / 意向锁定 / 漏斗回填）。
- **平台候选人写回档案必须带稳定句柄**：凡来自猎聘等平台的候选人（进池、粗筛细抓定位、待定挂起），条目里必须记 `res_id_encode`（或详情 URL）——URL 会话参数当天失效；**id 亦会隔数周被平台轮换作废（2027-01-02 绵阳副总案实测：12 月句柄两周后开页全报「简历编号异常」壳页）**。隔周续办先取 1 人试开验证句柄活性，作废则公司框定向搜新卡（`--company` ≤3 家/轮）按姓名+公司匹配回填，勿拿旧句柄硬开（白耗平台访问）。底稿 JSON 存 `_lists/` 只是备份，档案本身要能独立定位到人，否则隔天续办得重搜（2026-12-19 用户指出此缺口）。
- **前三个推荐当校准样本**：每次被客户否掉都追问真实原因（技能不足 / 级别不符 / 风格不对），回填进岗位卡与搜索式；跳过这步，推到第四五个还在原地打转（2026-12-22 借鉴 Talent Mapping 六步法确立）。
- **红线二值判定**：岗位卡「红线」只做「过/不过」二值判定，任一不过即淘汰，禁止揉进 5 维连续分；「待核实」不是「过」，必须挂核实动作+截止时间（2026-12-23 星联电子案 C08 漏判确立）。

## hlc 寻访搜索前自检（强制，2026-12-23 确立）

> 起因：2026-12-23 天杰经理案，模型拿 12-20 旧案档案的搜索命令当模板（症状：用「公司名 渠道」关键词框逐家搜了 8 次、只抓第 1 页），无视 12-22 已上线的 `--company` 多公司一次搜和 `--pages` 翻页，被用户连续纠正。**教训：旧案档案的搜索记录是历史快照，不是当前用法。**

1. **先查能力再搜**：动 `hlc search` 前先跑 `hlc search --help`（或读 `hunter-cli/README.md` 命令表），以 CLI 当前参数为准；**禁止拿旧案件档案的搜索命令当模板**。
2. **公司定向的标准姿势（组合搜索）**：
   `hlc search "渠道" --company 海康威视 --company 大华股份 --company 宇视科技 --years "5-10年" --edu 本科 --pages 3`
   —— 公司框填多家（空格分隔一次输入）+ 关键词框 + 点「搜 索」按钮 = **一次请求同时带多公司+关键词**（2026-12-23 上线，`_type_combo`）。
   纯公司搜（不加关键词）用 `--company A --company B`；**禁止再用「公司名 职位词」关键词框逐家搜（旧做法，N 家=N 次配额 + 每家大厂只见 30 卡）**。
3. **`--pages` 默认 1 页=30 卡**：目标公司是大厂（海康/大华/宇视类）或命中可能 >30 卡，**必须 `--pages 2~3`**，否则只看到第一页零头。每多翻 1 页计入每日量控。
4. **搜前看配额**：`hunter-cli/state/daily_search_count.json`（每日上限 40，搜 1 次 + 每翻 1 页都 +1）；到量即停。
5.5. **新功能冒烟测试（2026-12-25 确立）**：任何 hlc 新参数/新交互（如 --job 多词、--match、新筛选器）首次上生产前，先 `--pages 1` 小样跑一次验证行为（回执 keyword/applied_filters/卡片内容三核对），确认无误再正式跑。当天私域案 5 次废跑（配额 8 次白烧）全部源于「新功能直接上生产」。
5. **res_id 机器直拷**：细抓脚本里的 res_id 一律从 `candidates/_lists/*.json` 的 `cards[].resume_id` / `items[].encodeResId` 抽取（`python3 scripts/hlc_resume_ids.py gen <底稿.json>` 生成脚本行；生成后 `python3 scripts/hlc_resume_ids.py check <细抓.sh> <底稿.json...>` 校验），**禁止手抄 24 位随机串**（2026-12-23 阿\*\* 抄错一位白耗 2 次细抓）。

   **已进机器层（2027-01-01 第 4 起事故后终版）——语义寻址**：Agent 命令行只写语义地址（`hlc resume 毛 九洲君合`、`hlc greet 刘 泸州金宸`、`hlc l-profile 盖春峰 京东安联`），编号由 hlc 从底稿卡片唯一命中后机器解析——随机串只在机器之间流转。裸编号/URL 仅人类后门（membership 闸门拒收不在底稿/\_raw/结构化档案的编号，`--allow-unknown-rid` 逃生门使用必记账）。档案正文里的 res_id 链接由 verify 门禁 5 R4 审计（mtime ≤3 天活跃档案）。

6. **搜索节奏防抖（2026-12-24 华金案后加固）**：`hlc search` 现在把节奏持久化在 `state/search_pace.json`：连续成功搜索 3 次 → 下一次强制随机长歇 6–12 分钟；触发验证码/账号异常 → 下次搜索前强制随机退避 30–60 分钟（连续触发退避区间翻倍，封顶 4 倍）。**不要用 `--force` 跳过这些等待**；多条独立 `hlc search` 命令也共享同一计数，不能靠拆命令绕过长歇。
   搜索回执必看 `page_title` / `url`：出现 `安全中心` / `safe.liepin.com` / `captcha` 就判 FAIL，哪怕 cards>0（翻页中途被劫持时页面会停在验证码页，hlc 曾误报 ok）。

7. **组合搜 0 卡 = 默认疑故障（2026-12-24 车泰斗案确立）**：多公司组合搜回执 `count_dom=0` 且无风控特征（page_title 正常、无验证码）→ 先 `hlc risk`（探熔断）+ `hlc daemon status/restart`（探常驻浏览器会话），核验后才许下业务结论——页面壳可正常加载（`page_title`「普通搜索」）而结果区不渲染，hlc 会把它当正常空结果落盘（`ok:false` 但不报错），真故障要到下一次命令才显式超时。**长歇后的第一次搜索出 0 卡，优先怀疑会话僵死而非数据为空**（车泰斗案实证：10 家 JD 点名同行×「渠道」僵死首跑 0 卡，重启后真跑 60 卡；若当业务空结果误报，整轮公司定向寻访报废）。修复路径：先 `hlc risk --clear` → 重跑（**不要 daemon restart**）；只有 daemon 真的死了才 `hlc daemon start`。⚠️ 2026-12-24 车泰斗案实测：`daemon restart`（SIGTERM 杀 Chrome）两次把登录 cookie 弄丢（cookie 23→13，lt_auth / liepin_login_valid / _h_ld_auth_ 消失 → 打开即 302 /account/login）——**重启 ≠ 保登录；profile 里有 cookie 不等于重启后还在**。每次故障跑照常计配额。

8. **搜前 off-limits 禁挖校验（2026-12-30 广州健康产投案确立）**：任何带 `--company` 的 `hlc search` 跑之前，定向公司名必须先过 `python3 scripts/offlimits_check.py --case <案件档案> --companies <公司> <公司>…`——命中案件档案「客户关联与禁挖名单」（客户本体/母集团/同集团兄弟机构）即拦下，**客户关联机构只可作转介绍源与公开情报参照，不可作挖角对象**（教训：金控系 4 人被误抓进池还标 A 级触达，招呼语一封就传回客户集团）。名单节缺失的档案先按模板补节再搜（拿不准的机构先入名单——禁挖宁可误拦不可漏放）。

### 搜索回执闸门（2026-12-24 华金证券案后新增，强制）

> 起因：2026-12-24 华金证券销售交易案，3 组关键词搜索全是 `--pages 1`（30/30/29 卡）、未跑 `--company` 多公司定向，Eval 却记「过」，被用户指出。
> 教训：**写过命令 ≠ 跑过；看过 `--help` ≠ 过了自检；「抽查 1 组」只是最低要求，不是上限。**

每次 `hlc search` 后，必须把**底稿 JSON 顶层字段**写进档案的「搜索回执」表（不得凭印象）：

| 字段 | 看点 |
|:--|:--|
| `keyword` | 本轮词组 |
| `company` | 公司定向轮必须**非 null**；null = 没带 `--company`（非公司轮要注明） |
| `pages_fetched` | 只抓 1 页 = 未完成 |
| `count_dom` | ≥30 = 可能封顶、未尽 |
| `applied_filters` | 城市 / 年限 / 学历 |
| `hint_pages` | 出现「只抓了第 1 页…后面大概率还有」→ 必须继续翻页 |

**硬闸门（任一不过 → Eval 直接判「驳」，禁止进下一阶段）**
1. `count_dom ≥30` 或 `hint_pages` 说「还有」→ 必须 `--pages 2~3` 重搜（`pages_fetched ≥2` 才算完）；
2. 本轮含公司定向 → 回执 `company` 非 null，且命令里有多个 `--company`（多公司一次请求）；不得逐家公司搜；
3. 第 1–5 条自检逐条写「已做 / 未做」，不能拿 `hlc search --help` 代替自检；
4. 搜索阶段 Eval 行必须写清 `pages_fetched / count_dom / company` 三值。**写进计划没跑 = 未完成**。

**一键校验**：`python3 scripts/search_gate_check.py candidates/_lists/<本轮底稿>.json`（有 FAIL 则 Eval 必驳；公司定向验收加 `--require-company`）。

## 长批次健康管理（内存 / 页面 / 登录，2026-12-24 车泰斗案确立）

> 车泰斗案 67 人细抓花了 ~2 小时：Chrome 渲染进程反复崩（TargetClosedError 每 4–11 个 resume 一次）、两次 daemon restart 丢登录、5 份登录页假 ok。教训如下。

1. **内存才是信号，页数不是**：不设「页数 >N 就清」的绝对阈值，**永远不要按页数一刀切**（Chrome 标签页=触达工作台，≥62 分页面常驻）。看 `memory_pressure` free% / `sysctl vm.swapusage` / Chrome RSS 决定要不要清（本案 free 低到 62MB、swap 10.9GB 才真出事）。正常内存下 5 页 10 页都不该动。
2. **要清按优先级**：① 综合分 <62 → 按原规则 `hlc closetab`；② 细抓已成功、还没评分的 → 可临时清；③ ≥62 常驻页 / 正在操作的页 → 不动。清完复核内存是否回落。
3. **页面数变少先确认是谁做的**（用户可能手动关）——问一句，不要自行补开。2026-12-24 曾把用户手动关页误判为 Chrome 丢页。
4. **熔断恢复**：先看 `state/risk.json` 中是否有 `agent_flag: true`（账号级 Agent 检测标记）：
   - **有 `agent_flag`（最严重）**：所有自动化命令保持阻塞，**不可用 `hlc risk --clear` 解除**。解除条件：先在猎聘官网人工确认无异常并正常使用 ≥ 1 天，再执行 `hlc risk --clear --confirm-agent-flag`。阻塞期间的细抓改由人工在网页端逐份查阅。
   - **无 `agent_flag`（普通熔断）**：只 `hlc risk --clear` → 重跑；**不要 restart daemon**；daemon 死了才 `hlc daemon start`。
5. **每份保存后立刻三校验**：url 含 res_id、`text` 长度 >500、不是 `account/login` 登录页；不过就删掉重抓。`hlc resume` 登录页假 ok bug 已修（networkidle 后再查 URL）。
6. **细抓脚本自带 supervisor**：断点续跑（已有 ok 跳过）+ 每轮报 ok 数 + 自动 clear risk 续跑；失败关键字要匹配「停止记录」（`hlc risk` 本地熔断文案）+ **崩溃类错误**（`TargetClosedError`/`Connection closed`/`Browser closed`，2026-12-26 扩充），否则会在熔断后空转。
7. **日志别接 `| tail`**（缓冲看不见进度）：`cmd > log 2>&1` 或 `tee`，每行带时间戳。
8. **每 10–15 个 checkpoint**：查内存/页数/登录，并把这一批**立刻交下一阶段**（candidate-profile → match-scorer pipeline），别等 67 个全细抓完。具体命令见下方「滚动批次流命令速查」。
9. **细抓后不默认全员补招呼语**：个性化版只在用户明确指令时，按 `outreach-playbook/references/personalized-greeting.md` 四段式对指定对象生成、写档案 §3「触达弹药」（A 级优先，其余用 §2 岗位卡通用版）；未下指令不做，不是所有候选人都值得个性化投入（2026-12-27 用户纠正，取代旧「细抓后先补全员招呼语」口径）。

### 滚动批次流命令速查（2026-12-27 固化）

> 细抓进行中即开跑，不等全部抓完。结构化/评分/合并都是无风控的文档环节，可与细抓并行。
> **岗位卡未锁死前禁止开细抓**（卡面改动会让已评分作废）；**match 批次 ≥10 人/批**（逐人开会话 rubric 会漂移）。

```bash
# ① 细抓（滚动中，每 ~10 份落地跑一次下面的转换+结构化）
# 跨平台（2026-12-28 起，macOS/Linux/Windows 同一命令；旧 .sh 版仅 mac 历史案可用）：
# ⚠️ v2 终裁（D-20261230-01 规则④）：批量细抓默认页面模式（不带 --api）；API 模式限单发补漏
python3 scripts/resume_batch_parallel.py <ids文件> 1 <前缀>   # Windows 用 py -3 或 python

# ② raw → txt（页眉剥除 + res_id 元数据头）
python3 scripts/convert_raw_to_txt.py "candidates/_raw/<日期>_hlc细抓_<前缀>_A*.json" candidates/_txt <前缀>_

# ③ 并行结构化（4 worker × batch_api.py；模型经当前网关可用 claude-opus-5-5）
python3 scripts/profile_runner_parallel.py --workers 4 --model claude-opus-5-5
#   ↑ 默认 --env server/.env（真配置）。--env /nonexistent 只在会话已 export 正确网关时可用——
#     2026-12-30 三环案教训：盲目照抄 /nonexistent 导致 14/14 全败（nginx HTML 错误页）
#   ⚠️ 会话若已 export ANTHROPIC_*（_load_env 不覆盖已存在变量），会压住 server/.env——
#     用 env -u ANTHROPIC_BASE_URL -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_API_KEY 前缀跑；
#     批量前先 curl 一发最小请求验网关（402=欠费，504/html=网关不对）

# ④ 生成 match 派工清单 + sub-agent prompt（自动打印，复制即用）
python3 scripts/build_match_manifest.py --glob 'candidates/<日期>_*.md' --prefix <前缀> --batches <n>

# ⑤ 派 sub-agent：把 build_match_manifest.py 输出的「批次 K」prompt 各发给一个
#    Agent 工具调用（general-purpose），产出 _<前缀>_match_part{K}.md
#    （主会话继续盯细抓，不阻塞）

# ⑥ 全部 part 齐 → 合并候选池 + 闸门校验
python3 scripts/pd151_assemble_pool.py candidates/_lists/_<前缀>_候选池.md \
  candidates/_lists/_<前缀>_match_part*.md
python3 skills/match-scorer/scripts/match_gate_check.py candidates/_lists/_<前缀>_候选池.md
```

> **Windows 命令名**：下文所有 `python3` 在 Windows 上用 `py -3`（或装好的 `python`）；`scripts/` 相对仓库根执行。

滚动追加：第 ④ 步用 `--start <已有最大批次+1>`，第 ⑥ 步 part 全量重传。

## 风控节奏总览（2026-12-26 确立，强制）

> 起因：猎聘风控看的是**账号维度的候选人相关页面访问总量**，不是分开算。
> 之前只给 `search` 加了节奏，`resume`（细抓）和 `greet`（打招呼）裸奔，
> 导致"搜索 10 次 + 细抓 100 个 + 打招呼 30 个"在平台眼里是 140 次高频访问，
> 但本地 `search_streak` 只有 10、`daily_search_count` 只有 10——系统以为没超量。

**三层节奏（全部持久化在 `hunter-cli/state/`）：**

| 层 | 文件 | 管什么 | 阈值 |
|:--|:--|:--|:--|
| 命令级 | `search_pace.json` / `resume_pace.json` / `greet_pace.json` | 各自最小间隔 + 每日上限 + 验证码冷却 | search: 15s/40次；resume: 最小间隔30s/150次；greet: 最小间隔120s/50次（间隔=距上次不足时随机补齐） |
| 账号级 | `today_activity.json` | **所有候选人相关操作总数**（search+resume+greet+翻页+人工/插件 manual 分账） | 分档：敏感期 ≤25 / 常态爬坡 20-30-40（`hlc budget` 查/设）；硬顶 150 |
| 熔断级 | `risk.json` | 验证码/账号异常 → 全局停止 | 需 `hlc risk --clear` 人工确认 |
| **账号级 Agent 检测（2026-12-27 新增，最高级）** | `risk.json` 的 `agent_flag: true` | **所有 hlc 命令全部阻塞**（search/resume/greet/login） | **仅人工解除：官网正常使用≥1天 + `hlc risk --clear --confirm-agent-flag`；普通 `--clear` 会被拒绝** |

**铁律**：
- **账号日总量分两档（台账 #8/#9；v2 修订见 `decision-cards/D-20261230-01.md`，2026-12-30 终审）**：**敏感期**（验证码/锁定/agent_flag/异常后 **3 天内**）≤25 且搜索与大批细抓不叠加、大批拆日（**已进机器层**：hlc 自动取 min(档位, 25)）；**常态日**走预算爬坡 20→30→40（**已进机器层**：`state/budget.json` 档位，超档 hlc 硬停）。升档条件：当档窗内 **≥2 个批量日（≥20 次/日）且零风控信号**，用 `hlc budget 30` 升档；起点 **2027-01-04**（避开元旦基线失真）；「80+」条款已删除。溢出量走**人工浏览 + Hunter Capture 插件**通道（真人行为，L4 天然合规），用 `hlc activity --manual N` 记账——**人工/插件用量计入总量闸门**，不记账=报数低估（会计黑洞）。
- **执行前报数（#9 教训①；已进机器层 `hlc activity`）**：启动任何平台操作前，agent 必须先报「今日已用 N 次/当档上限」（含 hlc 与人工/插件分账），用户知情后才跑。
- **人机穿插（#9 教训②，v2 降级为 bonus 非承重）**：档位闸门在无穿插时必须自足；穿插仍鼓励（细抓批 ↔ 真人浏览交替），但 **AI 只备场（挑简历/排页面/计时/记账），不驱动浏览器**——AI 驱动浏览器正是 agent_flag 触发行为（台账 #3 惠集案）。
- **批量细抓默认页面模式；API 模式（`--api`）限单发补漏**——API 请求在服务端日志是「自称来自简历页但无页面加载与停留记录」的孤立 XHR，L4 异常面**大于**页面模式（v2 修订，原「等价记账」结论作废）。
- **禁止 `--force` 跳过节奏**——它只跳过"提醒"，不跳过"平台看到的行为"。
- **细抓并发 ≤3**——再高就撞 `resume_min_interval_s`（30s），worker 会排队空转。
- **触发验证码/账号异常 → 立即停**，`hlc risk --clear` 前不要重试任何命令。
- **出现「第三方 AI Agent 工具」账号级提示（2026-12-27 惠集暖通案确立）→ 自动化性质已定，调慢/换姿势/换浏览器都无解**：立即全线停用所有自动化操作猎聘的命令（含 hlc 与任何 Safari/AppleScript 脚本），细抓改人工网页端查阅 + Hunter Capture 插件抓取，落盘数据继续走本地流水线（结构化/评分/报告不碰平台）。恢复自动化的唯一前置条件是账号标记消退且人工解除 `agent_flag`。

## 开始新案件
1. 复制 `references/case-memory-template.md` 内容，新建 `案件档案_[客户简称]_[岗位简称]_[日期].md`。
2. 填入已知的客户与岗位信息（客户名、职位名、JD 原文或路径）。
3. 报告：已建档案，下一步是阶段① 岗位分析（调 `job-card-builder`）。

## 长线案件：季度刷新（可选，手动触发）
> 仅接长线客户 / 竞对盘点 / 关键岗位继任这类「需持续跟踪」的单时启用，散单不默认开。触发语：「季度刷新 XX 案件」「XX 案件自上一版以来变了什么」。

1. 定位该客户的历史案件档案与候选池（含 `candidates/_lists/` 历史底稿）。
2. 复用当初的 research prompt / 搜索式重跑，**只问「自上一版以来变了什么」**：谁换雇主 / 换岗 / 升迁、目标公司组织或业务变动、新出现的对口人选。
3. 变动项标「已变动 + 来源 + 日期」写回候选池；超过 6 个月未刷新的地图标「已过期，需重跑」。
4. 纪律沿用 sourcing-scout：每条变化带来源；事实 / 推断 / 待验证 三档分开，无来源标「待验证」，不补造；长线刷新按 `sourcing-scout` **模式 B 完整 Mapping** 版本化写回档案 §3「对口企业 Mapping」vN（含市场覆盖度 E1–E7，>6 个月未刷新标「已过期，需重跑」）。

## 参考文件
| 文件 | 用途 |
|:--|:--|
| `references/case-memory-template.md` | 案件档案模板（开始新案件时复制） |
| `references/hunter-interview-outline.md` | **猎头访谈提纲模板**（阶段④ 前置：打电话前出 30 分钟提纲，通完回填第 5 节 4 字段） |
| `references/examples/访谈提纲_江开莉_C19_2026-12-17.md` | 访谈提纲实例（30 分钟版） |

## git 提交纪律（2026-12-25 用户确立）

- **skill / 工具代码 / SOP 的改动** → 推送到 **HunterSop 分发仓**：`git@github.com:negrouzhou-commits/HunterSop.git`。⚠️ **HunterSop 远程是 sha256 对象格式，与本地 Hunter（sha1）历史不互通，`git push sop` 必报 hash 算法错（多次踩坑，2026-12-30 根治）**——推送**一律走** `python3 scripts/push_sop.py -m "提交消息"`：自动同步白名单路径（`skills/`、`scripts/`、`hunter-cli/`（不含 `state/`）、`extension/`、`server/`、根级流程文档等，白名单硬编码在脚本里，案件数据永不入单）到常驻独立 clone `~/proj/HunterSop`（`HUNTER_SOP_DIR` 可覆盖），在那边 commit + push。**禁止直接 `git push sop`**；Hunter 仓内已无 `sop` remote（2026-12-30 删除，两仓彻底解耦），URL 由独立 clone 自身持有。
- **判断"某文件该不该进 sop"看性质不看现状**：目录在 sop 里缺席 ≠ 不该收（2026-12-25 教训：hunter-cli 因「sop 里没有」被误判为 Hunter 专属，漏提交一晚改动后补收）。工具代码（hlc CLI、lint/校验脚本）、skill、流程模板都属 sop；拿不准就问用户，别自行划界。
- **案件相关一律不提交任何远程**：`案件/`、`candidates/`、`岗位/`、`客户信息/`、`推荐报告/`、`侯选人简历/` 等业务数据不进 HunterSop（含候选人隐私与业务机密）。
- 两个远程各司其职：`origin` = Hunter 全量备份（vault 定期自动备份，勿手动提交案件外改动）；`sop` = HunterSop 纯流程资产。手动提交时**只对明确路径 add，禁止 `git add -A`/`git add .`**。
- skill 仓库根其实是 `~/.dsh/skills/`（用户级）；仓库内 `skills/` 改动要**同步两处**（cp）再跑 `push_sop.py`。
