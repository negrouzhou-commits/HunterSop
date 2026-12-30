# 安装指南（三平台：macOS / Linux / Windows）

> AI 宿主里的用户也可以直接说「帮我安装 Hunter」，安装引导 skill（`skills/install-guide/`）会按档位带你走。

## 先选档位

| 档位 | 你能得到什么 | 需要装什么 |
|:--|:--|:--|
| **L1 纯插件** | 一键抓候选人页面/列表 → 粘贴给任意 AI（豆包/千问/WorkBuddy）结构化 | 只有 Chrome，1 分钟 |
| **L2 插件+服务** | 抓取自动落盘 `candidates/`，配合 skills 跑岗位卡/匹配/报告全文档流水线 | + Python 3.10+ 与一个 LLM API Key |
| **L3 全链路** | 猎聘搜索/并发细抓/打招呼自动化 + 滚动批次流水线 | + 你的猎聘猎头账号登录 + Chrome 有头 |

## L1 纯插件（唯一一步）

1. Chrome 打开 `chrome://extensions` → 右上角开「开发者模式」
2. 「加载已解压的扩展程序」→ 选本目录的 `extension/` 文件夹
3. 用：打开候选人简历页 → 点工具栏 Hunter Capture 图标

## L2 插件 + 本地服务

**Windows**：双击 `Hunter-Windows/install.bat`，按提示装（含开机自启 + API Key 配置）。
**macOS**：`bash scripts/install_service.sh`
**Linux**：`python3 server/server.py`（或自建 systemd）

装完浏览器打开 `http://127.0.0.1:8765/` 配置 API Key（DeepSeek/豆包方舟/千问百炼等 OpenAI 兼容 key 均可）。

## L3 全链路（在 L2 基础上）

**前置**：Python 3.10+、Chrome（Windows 上 Chrome/Edge 均可）。

```bash
# macOS / Linux
cd hunter-cli && ./setup.sh          # agent 非交互跑：./setup.sh --auto
hlc search "测试关键词" --pages 1 --json   # 首跑冒烟（强制小样）

# Windows (PowerShell)
cd hunter-cli; .\setup.ps1
.\.venv\Scripts\python.exe -m hlc search "测试关键词" --pages 1 --json
```

登录用**你自己的猎聘猎头账号**扫码；平台风控记在你账号上（每日配额多案共享，`--force` 禁用）。

**验收**（退出码 0 = 装好）：

```bash
bash scripts/verify.sh --quick       # macOS / Linux
py -3 scripts\verify.py --quick      # Windows
```

## skills 装到你的 AI 宿主

- **Claude Code**：本仓库的 `.claude/skills` 已指向 `skills/`（Windows 用 `mklink /J .claude\skills ..\skills`）。
- **WorkBuddy / 其它宿主**：把 `skills/` 整目录拷进宿主的 skill 根目录即可。WorkBuddy 用户请看一步步图文手册：[`docs/WorkBuddy-使用手册.md`](docs/WorkBuddy-使用手册.md)（纯插件流 + skills 流两条路线）。

## 已知坑速查

- Windows 上 `python3` 会弹 Microsoft Store 存根 → 一律用 `py -3`；建议 `setx PYTHONUTF8 1` 防中文乱码。
- 分发包 `Hunter-Windows/` 是快照；若其插件版本（manifest.json 的 version）低于仓库 `extension/`，以仓库为准。
- 新机器装好后首轮搜索减半（1–2 轮），风控冷却跟账号走不跟机器走。
