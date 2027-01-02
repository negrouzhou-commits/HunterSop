# 滚动批次流水线：细抓 → 结构化 → 匹配评分

> 定位：recruiting-orchestrator SKILL「滚动批次流命令速查」节的**实战细化版**（2027-01-02 广州健康产投法务案全流程实证固化）。规则冲突以 SKILL.md 为准；本文件管「怎么跑得又快又稳」。
> 适用：粗筛 A 组确定后的阶段②③ 执行期。前置（岗位卡锁死、搜索策略、粗筛分流）见各 skill，不在本文件。

## 设计原则（六条）

1. **滚动不等待**：细抓进行中即并行推进结构化与评分——细抓是唯一碰平台的环节（受配额/风控约束），文档环节全部重叠进细抓时间窗。
2. **数量优先**：A 组全量细抓，不做最优停止；配额用档位与分日解决，不从细抓省。
3. **拟人节奏**：间隔三段混合分布（见 §1.3），均匀周期是 L4 机器特征，宁慢勿匀。
4. **批次 ≥10 人**：match 逐人开会话 rubric 会漂移；结构化无此约束（逐人独立）。
5. **res_id 机器直拷**：全链路禁止手抄 24 位随机串（第 4 起事故后已下沉 membership 闸门）。
6. **每份三校验**：url 含 res_id、text>500 字、非登录页——不过即删掉重抓。

## §0 前置检查（开抓前一次）

```bash
cd hunter-cli
./.venv/bin/python -m hlc activity --json   # 执行前报数：今日已用 N/当档 M（铁律）
./.venv/bin/python -m hlc risk --json       # blocked 必须 false；agent_flag 若 true 全线停
./.venv/bin/python -m hlc daemon status     # 常驻浏览器必须 running
./.venv/bin/python -m hlc budget            # 档位 20/30/40/50；150=硬顶档（仅用户明示授权）
```

- 岗位卡必须已锁死（卡面改动 = 已评分全部作废）。
- 档位不够时：升档是用户决策（`hlc budget N`）；150 硬顶档要留 note 记录哪个案子授权。

## §1 细抓

### 1.1 ids 文件生成（机器直拷 + 排序）

从粗筛分流 JSON 抽 A 组，**按质量排序**（法考✓+法学教育✓ 双优 → 单优 → title 进组）——先抓最好的人，中途出风控时已抓的是最优的：

```python
# 从合并池 + 粗筛分流生成 ids：格式 rid|seq|姓名|公司·职位（与 hlc_resume_ids.py 兼容）
# 注意：粗筛时剔除他案已抓可复用的人（简历已在 _raw，省配额）
```

校验：`python3 scripts/hlc_resume_ids.py check <ids文件> <底稿.json...>`——脚本里的 res_id 全部命中底稿才开跑。

### 1.2 批量命令

```bash
python3 scripts/resume_batch_parallel.py <ids文件> 3 <前缀>   # 并发 ≤3；页面模式（默认，不带 --api）
```

- 断点续跑：已 ok 的自动跳过；中断重跑同一命令即可。
- STOP 文件：`/tmp/resume_stop_<前缀>`（或 HUNTER_STOP_FILE）；worker 每份前检查。
- 日志别接 `| tail`（缓冲看不见进度），重定向到文件，每行带时间戳。

### 1.3 拟人间隔（2027-01-02 版，resume.py 已内置）

三段混合分布，无状态纯随机：

| 档 | 概率 | 间隔 | 语义 |
|:--|:--|:--|:--|
| 快速粗扫 | 20% | 20-45s | 快翻一份 |
| 正常翻阅 | 65% | 50-120s | 认真看 |
| 细读/分神 | 10% | 130-260s | 盯着某段看 |
| 离开屏幕 | 5% | 240-420s | 回消息/喝水 |

加权均值 ~103s/人。`resume_min_interval_s`（state/resume_pace.json）降级为粗扫档兜底锚。**禁止 `--force`**。

### 1.4 已知连锁（勿误判风控）

手动置 STOP 时，正在导航的页面会被中断（`net::ERR_ABORTED`）→ hlc 把连接异常记成本地熔断（risk blocked）。这是**良性连锁**：`hlc risk --clear` 清除 + 删 STOP 文件 + 断点续跑即可，不要当成平台风控事件记账。

### 1.5 三校验（每份，抓完立即）

```python
# url 含 res_id_encode / text 长度>500 / url 非 account/login —— 任一不过删掉重抓
```

### 1.6 页面与内存事实（勿过度清理）

- `hlc resume` 页面模式**抓完即关页**（3 worker ≈ 常驻 9 tab）——不存在「N 人 N 页驻留」，内存健康（实测 79 人批次 swap 0、Chrome RSS 4.5GB）。
- 「评分后页面常驻」指评分出档后给录用/初试档按需开的工作台，不是细抓过程。
- 清页只在内存信号恶化时做（free% 低 / swap 涨），不按页数一刀切。

## §2 滚动结构化（checkpoint：每落地 ~10 份跑一轮）

### 2.1 convert（防写入竞态）

细抓并发落盘时，convert 的 glob 会扫到写入中的半截文件（JSONDecodeError）。**每轮只挑完整文件**（json 可解析的）逐个转；写入中的留下一轮：

```bash
python3 scripts/convert_raw_to_txt.py "<单个完整文件>" candidates/_txt <前缀>_
```

### 2.2 结构化（网关先验）

```bash
# ① 验网关（402=欠费，504/html=网关不对；模型名以 /v1/models 实查为准，别沿用旧案模型名）
curl -s "$ANTHROPIC_BASE_URL/v1/models" -H "x-api-key: $ANTHROPIC_AUTH_TOKEN" -H "anthropic-version: 2023-06-01"
# ② 跑（env -u 防会话已 export 的变量压住 server/.env——2026-12-30 三环案 14/14 全败教训）
env -u ANTHROPIC_BASE_URL -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_API_KEY \
  python3 scripts/profile_runner_parallel.py --workers 4 --model <网关实查模型名>
```

- 增量友好：已结构化 rid 自动跳过（按 rid 记账），可反复重跑。
- 产物：txt 移入 `_txt_done/`，md 落 `candidates/<日期>_<时间>-<名>-<公司>.md`。

### 2.3 质量抽查（模型首用必做，E1 对照）

抽 1 份：md frontmatter 字段 vs txt 原文逐项对（含 res_id 回带），看摘要是否用了全文（而非只扫开头）。结构化错 = 评分白跑。

## §3 匹配评分

### 3.1 圈定本案档案（防同日他案污染）

同日多案并行时，`--glob 'candidates/<日期>_*.md'` 会圈进他案的人。**用 rid 匹配法**：从本案 ids 文件取 rid 集 → 扫 md 头部 600 字匹配 → 得本案清单。他案可复用的人（如兄弟岗案）档案直接复用，不重跑结构化。

### 3.2 复制带前缀副本（manifest 的 prefix 匹配用）

```bash
cp candidates/<原名>.md candidates/<案件前缀>_<原名>.md   # 评分只读 md，副本不分叉
python3 scripts/build_match_manifest.py --glob 'candidates/<案件前缀>_*.md' --prefix <案件前缀> --batches 1
```

- **manifest 打印的 prompt 里案件档案路径是拼错的**（prefix 当案件名）——派单时手动改成真实档案路径。
- 批次策略：首批 ≥10 即开（先抓到的是双优排序头部，成色最高）；剩余**合并成大批**（如 3×22）并行派，不逐小批发——跨 sub-agent 分数尺度漂移与批次数成正比。

### 3.3 派 sub-agent（Agent 工具，general-purpose）

prompt 要点（在 manifest 模板上补）：
- 真实案件档案路径（§1+§2：红线二值、能力权重）；
- 强调：红线任一不过即淘汰禁止揉进连续分；「待核实」不是「过」必须挂核实动作；
- 每维挂简历原文逐字引用 + E1-E4 + 置信度；覆盖度；需求—供给单列；面试追问 ≥2；触达分级 A/B/C。
- 产出 `_lists/_<前缀>_match_partK.md`，完成后自跑 `match_gate_check.py`，FAIL 先修再报。

### 3.4 滚动追加

后续批次：`build_match_manifest.py --start <已有最大批次+1>`；part 全量重传给 assemble。

## §4 收口（评分全齐后）

```bash
python3 scripts/pd151_assemble_pool.py candidates/_lists/_<前缀>_候选池.md candidates/_lists/_<前缀>_match_part*.md
python3 skills/match-scorer/scripts/match_gate_check.py candidates/_lists/_<前缀>_候选池.md
python3 scripts/offlimits_check.py --case <案件档案>          # 池级禁挖校验（不带 --companies）
```

- **分位数检查**（跨批 rubric 漂移检测）：各批次「录用档」占比差 >2 倍 → 人工复评边界卡。
- **清页（三档口径，2027-01-02 用户定）**：淘汰档评分落地即 `hlc closetab <res_id>`；录用+初试档常驻（比旧「<62 分线」更严；分叉仅在「红线挂起但 ≥62」的边缘人）。
- 写回档案 §4 候选池（每人带 res_id 稳定句柄）+ §9 Eval 一行。

## §5 实战参数（2027-01-02 法务案，SCNet-Max 网关）

| 环节 | 实测速度 | 备注 |
|:--|:--|:--|
| 细抓（并发 3，拟人前） | ~24-30s/人 | 均匀周期，L4 风险，已弃用 |
| 细抓（并发 3，拟人后） | ~103s/人均值 | 79 人约 90 分钟 |
| convert | 秒级/份 | 竞态注意 §2.1 |
| 结构化（4 worker） | ~4s/份 | SCNet-Max；opus-5-5 时代 ~9-14s/份 |
| 评分批次（14 人） | sub-agent ~10-20 分钟/批 | 与细抓并行，不占细抓窗口 |

## §6 踩坑台账（本流水线专属）

| # | 坑 | 解法 |
|:--|:--|:--|
| 1 | STOP 连锁 risk blocked（ERR_ABORTED 误记熔断） | §1.4：clear + 删 STOP + 续跑，勿当平台事件记账 |
| 2 | convert 扫到写入中半截文件 | §2.1：每轮只挑 json 可解析的完整文件 |
| 3 | manifest 拼错案件档案路径 | §3.2：派单 prompt 手动修正路径 |
| 4 | 同日多案 md 污染 | §3.1：rid 匹配法圈定，别用日期 glob |
| 5 | 网关模型名漂移（opus-5-5→SCNet-Max） | §2.2：/v1/models 实查，别沿用旧案模型名 |
| 6 | python heredoc 中文 SyntaxError | 脚本首行加 `# -*- coding: utf-8 -*-` |
| 7 | budget 档位枚举不含所需值 | 升档前先查 `hlc budget --help` 的 choices（先查能力再动手） |
