# Hunter Capture — 候选人一键抓取工具（纯插件版）

打开候选人页面，点一下浏览器工具栏图标，自动把页面整理成**结构化候选人档案**。纯浏览器运行——**无需 Python、无需本地服务、无需终端、无需"启动"任何东西**。

```
打开候选人页面 ──点图标──▶ 结构化（有 Key 自动 / 无 Key 生成指令）──▶ 复制 / 下载 .md
```

## 安装（唯一一步）

1. Chrome 打开 `chrome://extensions`
2. 右上角打开「开发者模式」
3. 点「加载已解压的扩展程序」，选择本项目的 `extension/` 文件夹
4. （可选）把插件图标固定到工具栏

## 使用

### 有 LLM Key（自动结构化）

1. 右键插件图标 → 「选项」，选提供商（DeepSeek / 豆包 / 千问 / 自定义）并粘贴 Key，保存
2. 打开候选人页面 → 点图标 → 自动结构化 → 结果弹出新标签页，可「复制全文」或「下载 .md」

### 没有 LLM Key（复制给 AI）

1. 打开候选人页面 → 点图标
2. 自动生成「结构化指令 + 原文」并复制到剪贴板
3. 粘贴到你的豆包 / 千问 / WorkBuddy 即可得到结构化档案

## 提供商 / Key 从哪来

| 提供商 | Key 申请处 |
|:--|:--|
| DeepSeek | platform.deepseek.com |
| 豆包（火山方舟） | console.volcengine.com/ark |
| 千问（阿里百炼） | bailian.console.aliyun.com |
| 自定义 | 任意 OpenAI 兼容端点 |

> Key 存在你自己的浏览器里（`chrome.storage`），只自己用，不上传、不共享。

## 目录结构

```
extension/
├── manifest.json      # 插件配置
├── background.js      # 抓取 → 清洗 → 结构化 / 生成指令
├── options.html/.js   # 设置页（选提供商 + 填 Key）
├── result.html/.js    # 结果页（复制 / 下载）
├── lib/turndown.js    # 网页转 Markdown
└── icons/
```

## 说明

- 抓取在浏览器里完成，登录态、会员可见内容都能抓到。
- **有 Key**：清洗后的正文发送给你选的 LLM 提供商做结构化。
- **无 Key**：全程本地，只生成指令 + 复制到剪贴板，数据不出本机。
- 插件申请了 `https://*/*` 访问权限，是因为要直接调用 LLM API（DeepSeek / 豆包 / 千问等）；数据只发往你配置的那家提供商。

## 可选：本地服务版（开发者自用，自动存 candidates/）

如果你想要「自动保存到 `candidates/` 文件夹」而不是「复制 / 下载」，可以继续用本地服务：

```bash
./setup.sh                      # 装依赖
./scripts/install_service.sh    # 注册后台服务（开机自启）
```

服务版代码在 `server/`，网页配置页 `http://127.0.0.1:8765/`。**终端用户无需这一步。**
