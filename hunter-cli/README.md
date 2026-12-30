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
| 常驻优先 | `daemon start` 后所有命令复用常驻浏览器（2026-12-19 起）；daemon 不在时回退「拉起→执行→关闭」临时模式，登录态保留在 state/profile/ |

## 快速开始

### macOS / Linux

```bash
# 1. Clone 仓库
git clone git@github.com:negrouzhou-commits/HunterSop.git
cd HunterSop/hunter-cli

# 2. 一键初始化（自动装环境 + 登录）
./setup.sh

# 3. 开始使用
./bin/hlc search "嵌入式 CNC" --json
```

### Windows

```powershell
# 1. Clone 仓库
git clone git@github.com:negrouzhou-commits/HunterSop.git
cd HunterSop\hunter-cli

# 2. 一键初始化（PowerShell）
.\setup.ps1

# 或用批处理
.\setup.bat

# 3. 开始使用
.\.venv\Scripts\python.exe -m hlc search "嵌入式 CNC" --json
```

## 系统要求

| 要求 | 说明 |
|:--|:--|
| Python | 3.10+（推荐 3.12） |
| Chrome | 系统 Chrome / Chromium / Edge（有头模式，不支持无头） |
| 操作系统 | macOS / Linux / Windows（需要图形界面） |
| 网络 | 能访问 h.liepin.com |

### Windows 特别说明

- **Python**：从 [python.org](https://www.python.org/downloads/) 下载，安装时勾选 "Add Python to PATH"
- **Chrome**：安装 [Google Chrome](https://www.google.com/chrome/) 或 Microsoft Edge
- **PowerShell**：Windows 10/11 自带；如需执行脚本，可能需要 `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`
- **路径**：Windows 下 venv 在 `.venv\Scripts\` 而非 `.venv\bin\`

## 命令

| 命令 | 用途 |
|:--|:--|
| `login` | 打开 h.liepin.com 登录页等你扫码；登录态存入本地 profile |
| `search [关键词] [--kws ...] [--company ...] [--pages N] [--city/--years/--edu/--filter]` | 搜索人才：双通道取数（接口截获优先，DOM 卡片兜底）。**公司定向用 `--company` 多公司一次搜**；可加关键词做组合搜索；`--pages` 默认 1 页=30 卡，大厂/命中多时用 `--pages 2~3` |
| `resume <url>` | 读简历详情页正文（纯文本，结构化交给上层 AI） |
| `closetab <res_id...>` | 关闭常驻浏览器里对应简历标签页（评分不过线清场） |
| `greet <resume_id>` | 打开候选人沟通框（默认只填不发） |
| `sniff [--url] [--duration]` | 逆向辅助：监听页面全部 XHR/Fetch，你操作它记录，产出 `state/sniff-*.json` |
| `risk [--clear]` | 查看/清除本地风控停止记录 |
| `daemon start/stop/status/restart` | 常驻浏览器管理（CDP 复用，登录态常驻） |

### 搜索用法速查（2026-12-23）

```bash
# ① 关键词搜（泛池）
hlc search "嵌入式" --edu 本科 --pages 2

# ② 公司定向（多公司一次搜，推荐）
hlc search --company 深南电路 --company 胜宏科技 --company 生益科技 --edu 本科 --pages 3

# ③ 公司+关键词组合（公司框+关键词框+点搜索按钮=一次请求）
hlc search "渠道" --company 海康威视 --company 大华股份 --company 宇视科技 --pages 3

# ④ 职位名称框搜索（按工作经历职位字段匹配，比关键词精准）
hlc search --job "渠道总监" --company 海康威视 --pages 2

# ⑤ 多城市合并（逗号分隔，一次搜索覆盖多城）
hlc search "嵌入式" --city "成都,重庆,绵阳" --edu 本科 --pages 2
```

## 配置

所有接口/选择器/节奏参数在 `config/hliepin.json`，平台改版改配置不改代码。

关键配置项：
- `pace.search_min_interval_s`：搜索最小间隔（默认 15s）
- `pace.resume_min_interval_s`：细抓最小间隔（默认 30s）
- `pace.greet_min_interval_s`：打招呼最小间隔（默认 120s）
- `limits.max_daily_activity`：每日总操作上限（默认 150）
- `limits.max_interactive_logins_per_24h`：24h 内交互式登录上限（默认 3）

## 风控说明

hlc 有四层节奏控制（防平台风控；2026-12-30 v2 加预算档位层）：

| 层 | 文件 | 管什么 | 阈值 |
|:--|:--|:--|:--|
| 命令级 | `state/search_pace.json` 等 | 各自最小间隔 + 每日上限 | search: 15s/40次；resume: 最小间隔30s/150次；greet: 最小间隔120s/50次（间隔语义=距上次不足时随机补齐，非固定区间） |
| **预算档位级（v2）** | `state/budget.json` | 爬坡档 20/30/40，超档三命令全部硬停；敏感期（risk.json 3 天内有事件）自动收紧为 min(档位, 25) | `hlc budget` 查/设档 |
| 账号级 | `state/today_activity.json` | 所有候选人相关操作总数（**含 `manual`：人工/插件用量**，`hlc activity --manual N` 记账） | 150 次/天 |
| 熔断级 | `state/risk.json` | 验证码/账号异常 → 全局停止 | 需 `hlc risk --clear` 人工确认 |

**报数与记账（v2）**：
- `hlc activity` — 执行前报数：「今日已用 N/当档 M」（hlc 操作与人工/插件分账）
- `hlc activity --manual N` — 真人浏览 / Hunter Capture 插件抓取后记账 N 次；人工用量**计入**总量闸门，不记账=报数低估
- 溢出量（>当档）走人工浏览 + Hunter Capture 插件通道，不硬闯闸门

**铁律**：
- 禁止 `--force` 跳过节奏——它只跳过本地提醒，不跳过平台看到的行为
- 触发验证码/账号异常 → 立即停，`hlc risk --clear` 前不要重试
- 出现「第三方 AI Agent 工具」账号级提示 → 自动化性质已定，需人工解除 `agent_flag`（流程：官网正常使用 ≥1 天 → `hlc risk --clear --confirm-agent-flag`）

## 常见问题

### Q: 登录后 Cookie 过期了怎么办？
A: 重新运行 `hlc login`，扫码或输密码重新登录。登录态保存在 `state/profile/` 里。

### Q: 提示「未找到系统 Chrome」怎么办？
A: 安装 Google Chrome / Chromium / Edge 任一即可。hlc 优先用系统 Chrome（有头模式，反检测更好）。

### Q: Windows 能用吗？
A: 可以。Windows 下用 `setup.ps1` 或 `setup.bat` 初始化，Chrome 路径已自动适配。

### Q: Linux 服务器能用吗？
A: 需要图形界面（X11/Wayland）。纯命令行服务器不行，因为 hlc 需要真实浏览器窗口（反检测要求）。

### Q: 怎么看风控状态？
A: `hlc risk` 查看当前熔断状态，`hlc risk --clear` 人工确认后解除。

## 开发

```bash
# 运行测试
cd hunter-cli
.venv/bin/python -m unittest discover -s tests

# 查看版本
hlc --version
```

> **连 daemon 浏览器的自写脚本**（CDP 检查/调试/批量操作）一律用 `hunter-cli/.venv/bin/python` 运行，且导入 `patchright`（不是 `playwright`）——venv 里装的是隐身分叉 patchright，系统 python 没有这套依赖（2026-12-30 教训）。
>
> **ruff（提交墙静态层，2026-12-30）**：`hunter-cli/.venv/bin/pip install ruff`——提交墙 hook（scripts/commit_quality_gate.py）用它做增量检查，缺失时提交被拦并提示安装。

## 许可证

私有项目，仅供内部使用。
