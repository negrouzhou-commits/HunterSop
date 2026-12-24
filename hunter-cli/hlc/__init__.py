"""hlc — Hunter Liepin CLI（猎头端 h.liepin.com 自动化）

参考 liepin-cli 架构 + Patchright 反检测运行时 + nodriver 行为哲学，从零实现：
- 常驻独立 profile 的系统 Chrome（有头、真实浏览器）
- 登录态复用 + 登录频率限制 + 本地风控熔断
- 人类节奏模拟（随机延迟、逐字输入）
- 接口/选择器配置驱动（config/hliepin.json），平台改版改配置不改代码
- --json 输出，供 Claude Code 等 Agent 编排
"""

__version__ = "0.1.0"
