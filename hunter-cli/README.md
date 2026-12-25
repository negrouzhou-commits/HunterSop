# hlc — Hunter Liepin CLI（猎头端自动化）

自研的猎聘**猎头端（h.liepin.com）**自动化命令行。专为 Claude Code 等 AI Agent 编排设计。

> 背景：开源 liepin-cli 只支持企业 HR 端（lpt.liepin.com），猎头账号无法使用；
> 本工具参考其架构 + Patchright 反检测运行时 + nodriver 行为哲学，从零实现，针对 h.liepin.com。

## 设计原则

| 原则 | 实现 |
|:--|:--|
| 真实浏览器 | 系统 Chrome（有头、`channel=chrome`），独立持久 profile：`state/profile/` |
| 反检测 | Patchright（打过补丁的 Playwright 内核，修复 runtime 泄漏指纹）；绝不无头 |
| 像人 | 随机延迟（0.6–1.8s）、逐字输入（60–180ms/字）、搜索节流（默认 15s 间隔） |
| 保守刹车 | 页面异常即熔断：`state/risk.json` 本地停止记录，人工核验后 `hlc risk --clear` |
| 登录克制 | 24h 内交互式登录上限 3 次；登录态长期保留在 profile |
| 配置驱动 | 接口/选择器全部在 `config/hliepin.json`，平台改版改配置不改代码 |
| Agent 友好 | 所有命令支持 `--json`；逆向线索自动存档 `state/discovery.json` |
| 无常驻 | 每条命令拉起→执行→关闭，不维护守护进程（杜绝连接残局） |

## 安装 / 使用

```bash
cd hunter-cli
python3.12 -m venv .venv && .venv/bin/pip install patchright   # 首次
hlc login                    # 扫码登录一次（已登录则直接复用）
hlc search "嵌入式 CNC" --json
hlc resume "<简历详情页URL>" --json
hlc risk --json              # 查看熔断状态
```

`hlc` 命令已 symlink 到 `/opt/homebrew/bin/hlc`（指向 `bin/hlc`）。

## 命令

| 命令 | 用途 |
|:--|:--|
| `login` | 打开 h.liepin.com 登录页等你扫码；登录态存入本地 profile |
| `search [关键词] [--kws ...] [--company ...] [--pages N] [--city/--years/--edu/--filter]` | 搜索人才：双通道取数（接口截获优先，DOM 卡片兜底）。**公司定向用 `--company` 多公司一次搜**；可加关键词做组合搜索（公司框+关键词框+点搜索按钮=一次请求）；`--pages` 默认 1 页=30 卡，大厂/命中多时用 `--pages 2~3` |
| `resume <url>` | 读简历详情页正文（纯文本，结构化交给上层 AI） |
| `closetab <res_id...>` | 关闭常驻浏览器里对应简历标签页（评分不过线清场） |
| `greet <resume_id>` | 打开候选人沟通框（默认只填不发） |
| `sniff [--url] [--duration]` | 逆向辅助：监听页面全部 XHR/Fetch，你操作它记录，产出 `state/sniff-*.json` |
| `risk [--clear]` | 查看/清除本地风控停止记录 |
| `daemon start/stop/status/restart` | 常驻浏览器管理（CDP 复用，登录态常驻） |

### 搜索用法速查（2026-12-23）

```bash
# ① 关键词搜（泛池）
hlc search "海外 渠道 经理" --years "5-10年" --edu 本科 --pages 2

# ② 公司定向（多公司一次搜，不带关键词）
hlc search --company 深南电路 --company 胜宏科技 --years 10年以上 --pages 2

# ③ 公司 + 关键词 组合（多公司 + 职位词，一次请求）
hlc search "渠道" --company 海康威视 --company 大华股份 --company 宇视科技 \
  --years "5-10年" --edu 本科 --pages 3

# ④ 职位名称框（title 字段精准匹配，2026-12-25 新增；比关键词全文搜干净——关键词全文会把简历里顺带
#    提一句「渠道」的边缘人也带出来，职位框只匹配工作经历的 title 字段）
hlc search --job 渠道总监 --range past --pages 2          # 过往职位（第 2 段及以后）也命中
hlc search --job 渠道总监 --range present --pages 2       # 只匹配最近一段（现任渠道总监）
hlc search --job 渠道经理 --company TENWAYS --company 大鱼智行 --pages 2   # 公司框+职位框一次请求

# ⑤ 多职位词一次搜（2026-12-25 新增）：--job 可重复（或逗号分隔）→ 合成「词1 词2 词3」空格串写在同一职位框
#    （平台规则：职位名称框关键词之间固定 OR；不是多 tag，该框是单选 AntD Select）
hlc search --job 社群运营 --job 用户运营 --job 社媒运营 --city 深圳 --years 1-3年,3-5年,5-10年 --edu 本科 --pages 2

# ⑥ 关键词「包含任意关键词」OR 模式（2026-12-25 新增）：默认 all=包含全部关键词（AND），any=包含任意（OR）
hlc search "TikTok Instagram 海外社媒 出海 DTC" --match any --city 深圳 --pages 4

# --range：all=全部职位（默认）/ present=目前职位 / past=过往职位（帮助页：三档匹配范围）
```

> 教训（2026-12-23）：勿再用「公司名 职位词」关键词框逐家搜（旧做法，N 家=N 次配额、每家大厂只看 30 卡）；
> 勿把旧案件档案的搜索命令当模板——以 `hlc search --help` 为准。细抓脚本 res_id 用 `scripts/hlc_resume_ids.py gen/check` 机器直拷，禁手抄。
> 提效（2026-12-25，源自猎聘搜索帮助页 https://h.liepin.com/userrules/userrule?TABSTYPE=4#searchHelp）：
> 找人页三个框——**职位名称（OR 逻辑，title 字段）**、**关键词（可选「包含全部/包含任意」）**、**公司名称（OR）**，
> 框之间是「且」。职位/公司框右侧各有 全部/目前/过往 范围下拉。挖某个职能的人优先 `--job`（精度高），
> 挖复合特征（title+技能词）用 `--job` + 关键词框或 `--job` + `--company` 组合。
> 多 title 同职能岗（如「社群运营 / 用户运营 / 社媒运营」）= `--job` 重复多次，hlc 合成空格串「词1 词2 词3」
> 一次请求（平台：职位名称框关键词间固定 OR；重叠卡自动去重）。⚠️ 该框是单选 AntD Select、**不是多 tag**：
> 逐词点选会把词拼成一串（实测「社群运营用户运营社媒运营」= 废查询）；空格串后**不能 Esc**（清空输入框）、
> **不能 Enter**（会选中第一个联想项）→ 直接点「搜索」按钮。底稿 `job` 为 `词1|词2`、`jobs` 为数组，文件名 `词1+词2@职位`。
> 关键词框有「包含全部关键词 / 包含任意关键词」下拉（`.switch-keyword-type`），`--match any` 切 OR；
> 只对关键词框有效（与 `--job` 同用时是 AND，不能混）。`--years` 只认平台预设档
> （1-3年 / 3-5年 / 5-10年 / 10年以上，逗号可多选），**「2-8年」这类自定义区间挂不上**（需走页面「自定义」）。

## 平台改版怎么办

1. `hlc sniff` 抓一轮真实操作的接口清单
2. 对照 `state/sniff-*.json` 更新 `config/hliepin.json` 的 `api_patterns` / `card_selectors` / `input_selectors`
3. 重试 `search`；仍不行再改代码

## 与 Hunter 工作流的关系

```
hlc search（按案件搜索式） → 粗筛（岗位卡红线） → hlc resume（读选中的人）
  → candidate-profile 结构化 → match-scorer 入池 → 案件档案
触达类操作（打招呼/发消息）：v1 暂不实现，人工决策点保留。
```

## 边界与风险

- 本工具降低「被识别为自动化」的概率，**不消除账号风控**：量、节奏、转化率异常照样触发平台处置
- 触达类命令（greet/发消息）刻意未实现；后续若加，必须带显式确认门
- 仅自用；profile 里的登录态 = 你的账号凭证，勿外传 `state/` 目录
