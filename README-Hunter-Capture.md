# Hunter Capture — 候选人一键抓取工具

浏览网页时，点一下浏览器工具栏图标，把当前页面自动抓取 → 用 Claude 整理成**结构化候选人档案** → 保存为 Markdown 文件。

```
浏览(浏览器) ──点按钮──▶ 插件抓当前页 → 本地服务 ──Claude 结构化──▶ candidates/*.md
```

## 目录结构

```
Hunter/
├── extension/          # 浏览器插件（Chrome MV3）
│   ├── manifest.json
│   ├── background.js
│   └── lib/turndown.js
├── server/             # 本地服务（Python）
│   ├── server.py       # 接收抓取 → 结构化 → 保存
│   └── config.json     # 端口、模型、输出目录等
├── candidates/         # 候选人档案输出目录
├── setup.sh            # 一次性安装
├── start.sh            # 启动本地服务
└── README.md
```

## 快速开始

### 1. 安装依赖（一次性）

```bash
./setup.sh
```

### 2. 设置 API 凭据

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

> 或者用 `ant auth login` 登录，SDK 会自动读取登录凭据，无需手动设 key。
> 没有 key 时可在 <https://console.anthropic.com> 创建。

### 3. 启动本地服务

**推荐：安装为后台服务（开机自启、崩溃自动重启，之后无需手动启动）**

```bash
./scripts/install_service.sh
```

安装后服务由 macOS launchd 托管，开机自动运行、崩溃约 10 秒自动恢复。日常**不用再手动启动**。
卸载：`./scripts/uninstall_service.sh`

**或：临时前台运行（调试用）**

```bash
./start.sh
```

看到 `[Hunter] 服务已启动  http://127.0.0.1:8765` 即成功。需保持终端开着。

### 4. 加载浏览器插件

1. Chrome 打开 `chrome://extensions`
2. 右上角打开「开发者模式」
3. 点「加载已解压的扩展程序」，选择本项目的 `extension/` 目录
4. 把插件图标固定到工具栏（可选）

### 5. 使用

打开任意候选人页面（LinkedIn 主页、简历页等，需登录的页面也能抓，因为抓取发生在你的浏览器里带着登录态）→ 点一下工具栏的 **Hunter Capture** 图标 → 图标短暂显示 `✓` 即保存成功。

输出到 `candidates/`，文件名形如 `2026-12-09_143000-张三-某公司.md`。

## 配置（server/config.json）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `model` | `claude-opus-5-5` | 结构化用的模型。想省钱可改成 `claude-haiku-5-5`（约便宜 20 倍，抽取质量略降） |
| `port` | `8765` | 本地服务端口（改了也要同步改插件 `background.js` 里的 `SERVER_URL`） |
| `output_dir` | `../candidates` | 输出目录 |
| `max_input_chars` | `150000` | 发给模型的最大字符数，超出部分截断 |

## 常见问题

- **点图标显示 `✗` 且提示认证失败**：没有设置 `ANTHROPIC_API_KEY`，或服务未启动。原始内容会暂存为 `candidates/_raw_*.md`，设置 key 后可重抓。
- **抓不到内容 / 内容为空**：页面可能是重 JS 的单页应用，等页面加载完再点；或该页无正文。
- **想抓职位描述/公司页**：也能抓，会自动识别 `page_type` 并生成对应档案。
- **多个候选人同名**：文件名带时间戳（秒级），不会覆盖。

## 说明

- 抓取发生在浏览器里，登录态、会员可见内容都能抓到；数据只发到本机 `127.0.0.1`，不出本地。
- 结构化抽取默认用 `claude-opus-5-5`（准确性优先）。每条档案约消耗几万 token，成本约 0.1 元/条量级；改为 `claude-haiku-5-5` 可把成本降到约 1/20。
