---
name: install-guide
description: Hunter 工具链（Hunter Capture 插件 / 本地服务 / hlc 命令行 / 招聘 skills）在三平台（macOS/Linux/Windows）的安装引导与首跑自检。当用户要求「安装 Hunter」「部署这套工具」「换台机器装」「检查安装是否完整」时使用。
license: MIT
compatibility: 需 python3（或 Windows py -3）；平台各档位见文内对照表。
allowed-tools: Read Bash Glob Grep
metadata:
  version: "1.0.0"
---

# Hunter 安装引导（三平台）

> 目标：用户在任何一台 mac / Linux / Windows 机器上，按档位装好就能用。
> 主控（recruiting-orchestrator）发现「工具链未装好」的症状时也走本 skill。

## 0. 先判档位（问用户两个问题）

1. **用什么宿主跑 AI**？Claude Code / WorkBuddy / 豆包千问等聊天智能体 / 还没定。
2. **要不要平台自动化**（猎聘搜索、细抓、打招呼）？还是只用插件抓简历 + 文档流水线？

| 档位 | 包含 | 适合 |
|:--|:--|:--|
| **L1 纯插件** | Chrome 插件（`extension/`） | 只想一键抓候选人页面/列表，AI 结构化交给聊天宿主粘贴。零 Python、零终端。 |
| **L2 插件 + 服务** | L1 + 本地服务（`server/`） | 抓取结果**自动落盘** `candidates/`，配合招聘 skills 全文档流水线（岗位卡/匹配/报告）。 |
| **L3 全链路** | L2 + `hunter-cli`（hlc）+ 仓库 `scripts/` + 招聘 skills 全家桶 | 猎聘搜索/并发细抓/滚动批次流水线。需要用户**自己的猎聘猎头账号**登录，风控记在用户账号上，必须向用户明示。 |

## 1. 平台前置

| 前置 | macOS / Linux | Windows |
|:--|:--|:--|
| Python 3.10+ | `python3 --version` | `py -3 --version`（没有就去 python.org 装，勾选 Add to PATH） |
| Chrome（有头） | 系统 Chrome | Chrome 或 Edge 均可（hlc 已适配双路径） |
| 终端 | 自带 | PowerShell（如被策略拦：`Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`） |
| 编码 | 默认 UTF-8 | 建议设 `setx PYTHONUTF8 1`（一次性，防中文输出乱码） |

## 2. 各档位步骤

### L1 纯插件（三平台一致，唯一一步）

1. Chrome 打开 `chrome://extensions` → 右上角「开发者模式」。
2. 「加载已解压的扩展程序」→ 选仓库里的 `extension/` 文件夹。
3. 验证：打开任意候选人简历页 → 点工具栏 Hunter Capture 图标 → 有 Key 走「选项」填 Key 自动结构化；没 Key 自动复制「指令+原文」→ 粘贴到聊天宿主。

### L2 插件 + 本地服务

1. 先完成 L1。
2. 服务安装：
   - **Windows**：双击 `Hunter-Windows/install.bat`（若分发包里是旧版组件，见 §4 用仓库源刷新）；装完自动开机自启，配置页 `http://127.0.0.1:8765/`。
   - **macOS**：`bash scripts/install_service.sh`（launchd 常驻 `com.hunter.capture`）。
   - **Linux**：手动跑 `python3 server/server.py`（或自写 systemd unit）。
3. 在配置页填 API Key（OpenAI 兼容：DeepSeek/豆包方舟/千问百炼均可）。
4. 验证：抓一份简历 → `candidates/` 出现 `日期-姓名-公司.md` 且 `_raw/` 有原文。

### L3 全链路

1. 先完成 L2。
2. hlc 初始化（**用用户自己的猎聘账号扫码登录；agent 不得代登**）：
   - macOS/Linux：`cd hunter-cli && ./setup.sh --auto`（agent 非交互执行；登录让用户自己跑 `./bin/hlc login`）。
   - Windows：`cd hunter-cli; .\setup.ps1`（或 `.\setup.bat`）。
3. 首跑冒烟（强制，`--pages 1` 小样）：`hlc search "测试关键词" --pages 1 --json` → 检查回执 `page_title` 正常、`count_dom` ≥1、无验证码特征（出现 `安全中心`/`safe.liepin.com` 即 FAIL，停手跑 `hlc risk` 查熔断）。
4. 验收门禁：
   - macOS/Linux：`bash scripts/verify.sh --quick`
   - Windows：`py -3 scripts\verify.py --quick`
   - 退出码 0 才算装好。
5. skills 接线（按宿主）：
   - **Claude Code**：仓库内 `.claude/skills` 软链已带（mac/Linux 软链、Windows 用 `mklink /J .claude\skills ..\skills` 建 junction）。
   - **WorkBuddy 等其它宿主**：把 `skills/` 整目录拷进宿主的 skill 安装根目录即可，无软链依赖；WorkBuddy 用户的完整使用手册在仓库 `docs/WorkBuddy-使用手册.md`（纯插件流 + skills 流两条路线，装好后把手册路径告诉用户）。
6. 向用户明示三件事：① 平台风控记在其本人账号上（agent_flag 一旦触发全自动化停用，只能人工网页操作）；② `hlc` 所有节奏（搜索 15s/40 次、细抓最小间隔 30s+随机补齐/150 次、招呼 120-300s/50 次、账号日总量分档：敏感期 ≤25 / 常态爬坡 20-30-40、硬顶 150）**禁止 `--force` 跳过**；③ 每日配额多案共用，跨案统筹。

## 3. 装好后的验证清单（全平台跑一遍）

```
py -3 scripts\verify.py --quick   # Windows（或 python3 scripts/verify.py）
bash scripts/verify.sh --quick    # macOS / Linux
```
六条门禁里 tests/lint/wiring 必须过；search 门禁 `--quick` 跳过属正常（本轮没跑过搜索）。

## 4. 已知坑（安装期就拦下）

- **Windows 上敲 `python3`** 会弹 Microsoft Store 存根——一律 `py -3` 或 `python`。
- **`.venv` 结构不同**：POSIX 是 `.venv/bin/`，Windows 是 `.venv/Scripts/`——凡引用 venv python 的脚本都已按 `os.name` 自选，不要再写死。
- **STOP 文件**：细抓并发的 STOP 文件在系统临时目录（`tempfile.gettempdir()`），可用环境变量 `HUNTER_STOP_FILE` / `HUNTER_PACE_STOP` 指到固定位置方便查找。
- **分发包是快照**：`Hunter-Windows/` 目录若与仓库 `extension/`、`server/` 版本不一致（对照 extension `manifest.json` 的 `version`，≥2.1.0 为新），以仓库源为准刷新分发包再装。
- **风控是账号级的**：换机器不换账号，配额/熔断状态跟账号走；新机器装好后第一轮搜索减半（一次 1–2 轮）。
