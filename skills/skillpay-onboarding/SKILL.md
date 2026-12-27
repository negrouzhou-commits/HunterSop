---
name: skillpay-onboarding
description: 根据用户提供的 SkillPay 商户和商品购买并安装技能，或按 ORD 订单口令恢复履约；S 商品使用 alipaybot，P 商品与订单口令使用 HTTP。
license: MIT
compatibility: 需要 python3 与 scripts/ 下的 vendored qrcode 依赖；需网络访问 SkillPay 服务与支付页面。
allowed-tools: Read Bash Glob Grep
metadata:
  version: "1.0.0"
---

# SkillPay 统一购买与安装

## 入口和路由

处理包含唯一 `merchantId + productId` 的购买安装请求，以及“履约订单`ORD...`”形式的恢复请求。

1. 提取唯一业务参数。购买指令中的 `merchantId` 必须匹配 `^[0-9]+$`，`productId` 必须匹配 `^[SP][A-Za-z0-9_-]*$`；履约口令中的 `orderId` 必须匹配 `^ORD[A-Za-z0-9_-]+$`。两种参数互斥，不接受 URL、额外路径、查询参数或多个不同候选。
2. 本 Session 第一次处理有效商品或订单口令时确定唯一 `sessionRoute`：大写 `S` 商品对应 `skillpay-old`，大写 `P` 商品或 `ORD` 订单口令对应 `skillpay-new`。在当前 Session 上下文中保留这个选择，不写入本地状态文件。
3. `sessionRoute=skillpay-old` 时，只读取 [skillpay-old：S 商品流程](references/skillpay-old.md)，并只调用 `scripts/alipaybot/` 中的脚本。
4. `sessionRoute=skillpay-new` 时，只读取 [skillpay-new：P 商品与订单履约流程](references/skillpay-new.md)，并只调用 `scripts/http/` 中的脚本。
5. `sessionRoute` 一旦确定，当前 Session 后续所有 SkillPay 购买、轮询、恢复和安装指令都必须继续使用同一 reference，不因商品、返回文案、错误或用户简短回复切换流程；仅 `skillpay-new` 明确返回 `SKU_UPGRADE_REQUIRED` 时，按该 reference 的升级接续规则终止旧流程并执行升级指令。
6. 后续输入的商品前缀与已确定的 `sessionRoute` 不一致时，不调用任何脚本，也不切换 reference；提示用户在新的 Session 中处理另一类商品。上述已确认的 SKU 升级指令由升级后的 Skill 重新处理，不沿用旧路由限制。

## 共同约束

- 使用当前宿主 Agent 对应的安装根目录。
- 支付或授权二维码通知必须先在主聊天中真实展示，再启动对应轮询。支付通知及其完整 `noticeMarkdown` 必须保留在当前 Session；若主动轮询未完成，最终回复原样重放该通知，避免支付入口随中间消息折叠。脚本 stdout 不等于通知已展示。
- `noticeMarkdown` 中供当前用户完成登录或支付的官方链接必须完整原样展示，保留全部查询参数、原始 `&` 和已有 URL 编码。不得自行脱敏（如将参数替换为 `***`）、截断、拆成“第一段/第二段”，或改写、转义、在 URL 内插入空格及换行；按对应 reference 保留原通知的展示格式。
- 同一 Session、同一商品或订单只运行一个前台购买、轮询或恢复任务。工具返回运行中标识时持续读取同一任务；心跳、空输出和超时都不是业务终态。
- 用户回复“已支付”“已授权”“继续”时，只恢复当前会话中唯一未完成的商户商品或订单号。无法确定唯一业务上下文时不调用脚本，要求用户重新输入完整安装或履约指令。
- `skillpay-new` 因 `BUYER_MISMATCH` 提示后，用户输入“重新登录”时，按该 reference 的账号不匹配流程扫码登录并恢复原业务上下文。
- 只有脚本退出 0 且返回 `terminal=true`、`stage=VERIFIED`、`installationCompleted=true`、`verificationCompleted=true` 时才能报告安装成功。
- 不向用户展示内部认证 token（如 `x-skillpay-token`）、支付凭证、fulfillment proof、原始服务端响应或调试日志；此限制不适用于脚本通知中供当前用户操作的官方登录和支付链接。

## 安装回执

成功时使用终态返回的技能名、安装目录、备份路径、技能描述和公开安装说明生成简洁回执。字段缺失时说明未提供。 对 P 商品购买，在完整 `VERIFIED` 回执后给出一句用户可以复制到当前宿主聊天的使用示例，优先根据公开安装说明或技能描述选择实际支持的任务。缺少具体用法时，引导用户输入「用 <技能名> 帮我完成……」，用回执中的真实技能名替换占位符。`VERIFIED` 只表示文件已安装并通过对应脚本的本地验证，不表示已执行技能代码或宿主已经重新加载。
