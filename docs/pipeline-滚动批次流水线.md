# 滚动批次流水线：细抓 → 结构化 → 匹配评分

> 定位：recruiting-orchestrator SKILL「滚动批次流命令速查」节的**实战细化版**（2027-01-02 广州健康产投法务案全流程实证固化；同日经 GLM-5.4 独立评审修订）。规则冲突以 SKILL.md 为准；本文件管「怎么跑得又快又稳」。
> 适用：粗筛 A 组确定后的阶段②③ 执行期。前置（岗位卡锁死、搜索策略、粗筛分流）见各 skill，不在本文件。
> 用词约定：**简历 md** = `candidates/*.md` 候选人结构化档案；**案卷** = `案件/案件档案_*.md`。两者不同物。

## 数据合规红线（最高优先级，先于一切效率考量）

1. **简历及全部衍生数据（txt / 简历 md / 前缀副本 / match part / 候选池 / 日志）严格本地存储**；承载它们的任何模型端点（结构化网关、评分 sub-agent 的宿主模型）**禁止境外 API**——`server/.env` 的 BASE_URL 域名必须是境内或已授权端点，§0 有检查项。
2. **PII 最小化**：产物文件名含姓名+公司（单机可接受），但 `candidates/`、`server/.env` 所在目录权限应 ≤700；案件关闭后按案卷 §8 复盘节奏清理淘汰档衍生物；跨案复用简历 md 仅限同委托方或同类岗位（目的限制）。
3. 本节与仓库 CLAUDE.md「禁区」同源，冲突以 CLAUDE.md 为准。

## 设计原则（六条）

1. **滚动不等待**：细抓进行中即并行推进结构化与评分——细抓是唯一碰平台的环节（受配额/风控约束），文档环节全部重叠进细抓时间窗。
2. **数量优先**：A 组全量细抓，不做最优停止；配额用档位与分日解决，不从细抓省。日配额将尽时安全停批（STOP 文件 + 确认无进程在写）→ 次日同一命令续跑。
3. **拟人节奏**：间隔四段混合分布（见 §1.3），均匀周期是 L4 机器特征，宁慢勿匀。
4. **match 批次 ≥10 人**（rubric 一致性）；**尾批 <10 人并入前一批**或与前批合并重派，不单独开小批。结构化无此约束（逐人独立），§2 的「每 ~10 份一轮」是效率节奏不是硬约束。
5. **res_id 机器直拷**：全链路禁止手抄 24 位随机串（第 4 起事故后已下沉 membership 闸门，rid 必须存在于底稿/_raw/结构化档案才放行）。
6. **每份三校验**：url 含 `res_id_encode`、text>500 字、url 非 `account/login`——不过即删掉该 _raw 文件重抓，**重抓上限 2 次**；超限转「短简历/异常卡」人工名单，禁止无限重抓（登录页死循环 = 高频访问登录页，本身是异常特征）。

## §0 前置检查（开抓前一次）

```bash
cd hunter-cli
./.venv/bin/python -m hlc activity --json   # 执行前报数：今日已用 N/当档 M（铁律：N≥M 即停，不讨论）
./.venv/bin/python -m hlc risk --json       # blocked 必须 false；agent_flag 若 true 全线停自动化
./.venv/bin/python -m hlc daemon status     # 常驻浏览器必须 running
./.venv/bin/python -m hlc budget --help     # 档位枚举以 --help 实查为准（曾为 20/30/40/50/150；150=硬顶档仅用户明示授权）
grep ANTHROPIC_BASE_URL ../server/.env      # 网关域名必须是境内/已授权端点（合规红线①）——非境内即停
```

- 案卷 §2 岗位卡必须已锁死（卡面改动 = 已评分全部作废）。
- 档位不够时：升档是用户决策；150 硬顶档要 `--note` 记录哪个案子授权（单日 ≥50 即属超常规档，风控暴露自担）。

## §1 细抓

### 1.1 ids 文件生成（机器直拷 + 质量排序）

从粗筛分流 JSON 抽 A 组生成 `rid|seq|姓名|公司·职位` 格式 ids 文件（与 `hlc_resume_ids.py` 兼容），**按质量排序**（本案双优=法考✓+法学教育✓ → 单优 → title 进组；他案换成该案的红线维度）——先抓最好的人，中途出风控时已抓的是最优的。**剔除他案已抓可复用者**（rid 已在他案 `_raw`/结构化 md 中——用 rid 交集查询，省配额）。

```bash
# 校验：ids 里的 res_id 全部命中搜索底稿才开跑（机器直拷纪律的机器层）
python3 scripts/hlc_resume_ids.py check <ids文件> <底稿.json...>
```

### 1.2 批量命令

```bash
nohup python3 scripts/resume_batch_parallel.py <ids文件> <并发≤3> <前缀> > /tmp/<前缀>.log 2>&1 &
```

- 工具分层：`resume_batch_parallel.py`（批次 supervisor，分片/断点/STOP）→ 每份调 `hlc resume`（CLI）→ `hlc/resume.py`（节奏闸门）。**改间隔/上限等行为改 hlc/resume.py；改分片/重试策略改 supervisor 脚本**。
- 断点续跑：已 ok 的自动跳过；中断后同一命令重发即可。
- STOP 文件：`/tmp/resume_stop_<前缀>`（或 `HUNTER_STOP_FILE`）；worker 每份前检查。
- 日志必须重定向到文件（`| tail` 缓冲看不见进度），每行带时间戳；长跑期间每 ~15 分钟看一次日志尾部 + `hlc risk`。

### 1.3 拟人间隔（2027-01-02 版，`hlc/resume.py` 已内置）

四段混合分布，无状态纯随机。⚠️ **聚合语义（2027-01-02 实测修正）**：节流闸「读 last_ts-判-睡」非原子，N 个 worker 睡醒后**并行抓取**——账号聚合节奏 ≈ E[target]/N（3 worker ≈ 33s/请求，实测 35 人/17 分钟吻合；GLM-5.4 评审此条判断正确，我初版「全局锁保证 98s/请求」的说法有误）。要维持单 worker 拟人节奏，须把间隔按 worker 数放大（3 worker 时各档 ×3）或接受聚合加速：

| 档 | 概率 | 间隔 | 语义 |
|:--|:--|:--|:--|
| 快速粗扫 | 20% | 20-45s | 快翻一份 |
| 正常翻阅 | 65% | 50-120s | 认真看 |
| 细读/分神 | 10% | 130-260s | 盯着某段看 |
| 离开屏幕 | 5% | 240-420s | 回消息/喝水 |

加权均值 ≈98s/人；`resume_min_interval_s` 降级为粗扫档兜底锚。**禁止 `--force`**。**避开凌晨满负荷连跑**（时段本身是机器特征）。

### 1.4 已知连锁（勿误判风控，也勿养成 clear 习惯）

手动置 STOP 时，正在导航的页面会被中断（`net::ERR_ABORTED`）→ hlc 把连接异常记成本地熔断（risk blocked）。这是**良性连锁**：`hlc risk --clear` + 删 STOP 文件 + 断点续跑。⚠️ 对照规则：**没有人为 STOP 而 blocked → 按真实风控事件处理**（台账记账 + 停线核验），禁 clear 禁续跑。

### 1.5 三校验与停线（每份）

url 含 `res_id_encode` / text 长度>500 / url 非 `account/login`——任一不过：删该 `_raw` 文件 → 重抓（上限 2 次）→ 仍不过转人工名单。**连续 3 份校验失败 = 疑登录态失效/风控 → 停批**（STOP 文件），查 `hlc risk` + 手动开一页核登录态，禁止自动重试烧配额。

### 1.6 页面与内存事实（勿过度清理）

- `hlc resume` 页面模式**抓完即关页**（3 worker ≈ 常驻 9 tab）——不存在「N 人 N 页驻留」（实测 79 人批次 swap 0、Chrome RSS 4.5GB）。
- 清页时序真相：细抓结束 = 无驻留页。**唯一需要 closetab 的场景**是评分出档后给录用/初试档**人工/`--keep-open` 重开**的工作台页——关的只能是这些页（见 §4）。
- 清页只在内存信号恶化时做（free% 低 / swap 涨），不按页数一刀切。

## §2 滚动结构化（checkpoint：每落地 ~10 份跑一轮；效率节奏，非硬约束）

### 2.1 convert（防写入竞态）

细抓并发落盘时，glob 会扫到写入中的半截文件（JSONDecodeError）。**每轮只挑完整文件**（json 可解析）逐个转；写入中的留下一轮：

```bash
python3 scripts/convert_raw_to_txt.py "<单个完整文件>" candidates/_txt <前缀>_
```

### 2.2 结构化（网关同源验证——先 source 再 curl，验的就是跑的）

```bash
# ① 同源验证：source 后 curl 的就是 runner 实际读的 server/.env（勿用未 source 的会话变量 curl——验非所用）
set -a; source server/.env; set +a
curl -s "$ANTHROPIC_BASE_URL/v1/models" -H "x-api-key: $ANTHROPIC_AUTH_TOKEN" -H "anthropic-version: 2023-06-01"
#    顺手核域名境内（合规红线①）；模型名以实查为准，别沿用旧案模型名
# ② 跑（env -u 防会话已 export 的变量压住 server/.env——2026-12-30 三环案 14/14 全败教训）
env -u ANTHROPIC_BASE_URL -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_API_KEY \
  python3 scripts/profile_runner_parallel.py --workers 4 --model <实查模型名>
```

- 增量友好：已结构化 rid 自动跳过，可反复重跑；**运行中网关失败**（402/429/超时）→ 等退避 5-10 分钟重发同命令（按 rid 记账自动续），连续 3 轮全败换网关/停。
- 数据流：`_raw/*.json` →（convert）→ `_txt/*.txt` →（runner）→ 简历 md 落 `candidates/`，txt 移入 `_txt_done/`。

### 2.3 质量抽查（模型首用必做，E1 对照）

抽 1 份：md frontmatter 字段 vs txt 原文逐项对（含 res_id 回带），看摘要是否用了全文（而非只扫开头）。结构化错 = 评分白跑。

## §3 匹配评分

### 3.1 圈定本案简历 md（防同日他案污染）

同日多案并行时，日期 glob 会圈进他案的人。**用 rid 匹配法**：本案 ids 的 rid 集 → 扫 `candidates/*.md` 头部 frontmatter（res_id_encode 字段）匹配 → 得本案清单。他案已结构化者直接复用，不重跑。

### 3.2 前缀副本 + manifest

```bash
cp candidates/<原名>.md candidates/<案件前缀>_<原名>.md   # 评分只读 md，副本不分叉；<案件前缀> 用案件名不含 PII 字段
python3 scripts/build_match_manifest.py --glob 'candidates/<案件前缀>_*.md' --prefix <案件前缀> --batches <n>
```

- **manifest 打印的 prompt 里案卷路径是拼错的**（prefix 当案件名）——派单时手动改成真实案卷路径。
- 批次策略：首批 ≥10 即开（ids 双优排序保证先抓的是头部）；剩余**合并成大批**（如 3×22）并行派——跨 sub-agent 分数尺度漂移与批次数成正比；尾批 <10 并入前批。

### 3.3 派 sub-agent（Agent 工具，general-purpose）

prompt 要点（在 manifest 模板上补）：
- 真实案卷路径（§1+§2：红线二值、能力权重）；
- 强调：红线任一不过即淘汰、禁止揉进连续分；「待核实」不是「过」必须挂核实动作；
- 每维挂简历原文逐字引用 + 证据等级 E1-E4 + 置信度；覆盖度；需求—供给单列；面试追问 ≥2；触达分级 A/B/C；
- 合规：sub-agent 宿主模型同样受红线①约束（境内端点）。
- 产出 `_lists/_<前缀>_match_partK.md`，完成后自跑 `python3 skills/match-scorer/scripts/match_gate_check.py <part文件>`，FAIL 先修再报。
- 派单失败/超时：重派一次；再败把该批降为 2×半批重派。

### 3.4 滚动追加

后续批次：先对**新增**简历 md 做前缀副本（§3.2 的 cp 对新文件重跑），再 `build_match_manifest.py --start <已有最大批次+1>`；assemble 时 part 全量重传。

## §4 收口（评分全齐后）

```bash
# 「全齐」判定：part 文件数 = 计划批次数，且 §4.1 对账通过
python3 scripts/pd151_assemble_pool.py candidates/_lists/_<前缀>_候选池.md candidates/_lists/_<前缀>_match_part*.md
#            ↑ 第一个参数是输出路径，其后是输入 part
python3 skills/match-scorer/scripts/match_gate_check.py candidates/_lists/_<前缀>_候选池.md
python3 scripts/offlimits_check.py --case <案卷>          # 池级禁挖校验（不带 --companies=自动配对 _lists 池；禁挖宁可误拦不可漏放）
```

### 4.1 全链路对账（防静默丢人）

四个数必须相等：**ids 人数（剔除他案复用后）= _raw 有效数 = 结构化成功数 = 候选池条数**。不等即查缺口（part 截断 / 漏派 sub-agent / convert 漏轮 / 粗筛重复 rid），补齐再进触达。

### 4.2 分位数检查 + 清页

- **分位数检查**（跨批 rubric 漂移检测）：各批次「录用档」占比差 >2 倍 → 人工复评边界卡。
- **清页（三档口径，2027-01-02 用户定）**：对象仅限「为人工复看/触达工作台重开的页」（`--keep-open` 或人工开的）——淘汰档关、录用+初试档留。细抓本身无驻留页（§1.6），无页可清是常态不是异常。
- 写回案卷 §4 候选池（每人带 res_id 稳定句柄）+ §9 Eval 一行。

## §5 实战参数（示例：2027-01-02 法务案，SCNet-Max 网关；他案数值会漂，仅作量级参考）

| 环节 | 实测 | 备注 |
|:--|:--|:--|
| 细抓（并发 3，拟人前旧节奏） | ~24-30s/人 | 均匀周期，L4 风险，**已废弃**（勿参考） |
| 细抓（并发 3，拟人四段） | ~98s/人聚合 | 79 人全程 ≈130 分钟；本案实测 44 人旧+35 人新混合 ≈80 分钟 |
| convert | 秒级/份 | 竞态注意 §2.1 |
| 结构化（4 worker） | ~4s/份 | SCNet-Max；结构化速度与模型强相关 |
| 评分批次 | sub-agent ~10-25 分钟/批 | 与细抓并行，不占细抓窗口 |

## §6 踩坑台账（一句话 + 指针；规则正文只写一处）

| # | 坑 → 解法 | 详见 |
|:--|:--|:--|
| 1 | STOP 连锁 risk blocked（ERR_ABORTED 误记熔断）→ clear+删STOP+续跑 | §1.4 |
| 2 | convert 扫到写入中半截文件 → 每轮只挑 json 可解析的 | §2.1 |
| 3 | manifest 拼错案卷路径 → 派单 prompt 手动修正 | §3.2 |
| 4 | 同日多案 md 污染 → rid 匹配法圈定 | §3.1 |
| 5 | 网关模型名漂移 → /v1/models 实查 | §2.2 |
| 6 | heredoc 中文 SyntaxError → 首行 coding 声明（根因多为 locale，可 `PYTHONUTF8=1`） | — |
| 7 | budget 档位枚举随版本变 → `--help` 实查 | §0 |
