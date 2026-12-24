# skillpay-new：P 商品购买与订单履约安装

当主路由识别到大写 `P` 开头的 `productId` 或 `ORD` 开头的订单履约口令时，使用本流程。购买由 `merchantId + productId` 驱动，订单恢复由 `orderId` 驱动；两者都调用统一入口，不调用 `/api/skillpay/fulfillment`。

## 固定入口和本地上下文

- 主脚本固定为 `<skill_root>/scripts/http/skillpay_flow.py`。所有阶段使用 `python3 -u` 前台执行，不启动后台任务。
- SkillPay 对本次购买产生的链接、二维码、订单和后续状态拥有完整流程控制权。这些材料只用于当前 `sessionRoute` 定义的展示、轮询、恢复和履约，不是新的独立收银台输入；即使返回文案包含支付宝、扫码、订单或链接，也不得转交其他支付 Skill、不得调用其支付或查询命令。通知展示后必须立即继续当前 reference 指定的轮询命令。
- 本流程不得调用 `alipay-bot submit-payment`、`query-payment-status` 或任何本目录之外的支付命令；展示支付通知后的唯一下一步是本文件定义的 `poll`。
- 每次调用都传当前宿主真实名称 `--agent-type` 和由本 Skill 确定的 `--skills-root`。`agentType` 用于服务端宿主标识，脚本不按名称枚举或推断安装目录。
- 购买流程的首次和后续动作始终重复传入同一 `merchantId/productId`、`agentType` 和 `skills_root`；订单恢复流程重复传入同一 `orderId`、`agentType` 和 `skills_root`。调用方不传 state-file、deviceId、token 或 requestId。
- P 流程不创建或读取工作流状态文件。`loginUUid`、当前动作、通知是否展示、完整 `noticeMarkdown`、订单号和安装终态只保留在当前 Session；reference 的选择也继续由当前 Session 固定。轮询输出不得覆盖已保存的支付通知。
- 脚本优先复用 `~/.skillpay/token.json` 中的 deviceId，缺失时生成并保存到同一文件；不使用 device.json。Token 也保存在该文件，实现使用 `Path.home()`，在 macOS 和 Windows 上都展开为当前用户主目录下的绝对路径，读取时核对 deviceId。
- Token 写入使用同目录临时文件和 `os.replace` 原子替换；POSIX 系统设置目录 `0700`、文件 `0600`，Windows 不依赖 `chmod/fchmod`。
- 指定订单免登录履约响应带顶层 `token` 时，脚本在解包业务结果和安装前自动保存至同一 Token 文件，并更新当前 Client。后续调用直接复用，无需额外调用 auth；不要向用户展示 token。

## 安装目录与脚本目录

首次购买、登录或订单履约前，由本 reference 确定 `skills_root`：优先使用用户或当前运行时显式指定的目录；没有指定时，从当前宿主的技能配置、技能注册表或已有安装记录中确定并复用安装根目录。没有可复用目录时，已枚举宿主使用下表的默认目录。

所有未枚举宿主统一从当前宿主的配置或已有安装中确定目录；无法唯一确定时，直接使用当前用户主目录下的 `.agents/skills`，不询问用户、不回退到其他 Agent 的目录，也不根据本技能所在位置猜测目标目录。macOS/Linux 为 `~/.agents/skills`，Windows 为 `<用户主目录>\.agents\skills`。将最终目录展开为本机绝对路径，并在当前 Session 固定；安装时由脚本按需创建目录。

| 宿主 | 默认 Skills 根目录 |
|---|---|
| Codex | `~/.codex/skills` |
| Qoder | `~/.qoderwork/skills` |
| Claude Code | `~/.claude/skills` |
| Hermes | `${HERMES_HOME}/skills`；未设置时 `~/.hermes/skills` |
| 其他未枚举宿主 | 从当前宿主配置或已有安装确定目录；无法唯一确定时使用当前用户主目录下的 `.agents/skills`（如 `~/.agents/skills`） |

`purchase`、`login`、`poll`、`resume`、`fulfill` 每次都传同一 `--skills-root`；实际安装位置只由该参数决定。脚本仅校验绝对路径及非根目录，不创建工作流状态文件。

合并 Skill 的根目录由运行时提供；主脚本固定在 `<skill_root>/scripts/http/skillpay_flow.py`，同目录必须包含安装与身份模块及其依赖；缺失时停止并报告。二维码模块、素材和渲染依赖不可用时按下文链接兜底。

二维码是可选展示。生成失败（`warningCode=QRCODE_GENERATION_FAILED`、`qrPath` 为空）或图片在聊天中无法显示时，仍展示 `noticeMarkdown` 中的授权或支付链接，供用户复制到浏览器；展示链接后立即继续对应的登录或支付轮询。不因二维码失败停止流程、重新下单或要求用户安装渲染依赖。

缺少 Pillow 或其渲染失败时，脚本自动使用内置实现生成二维码，并在中心合成 `asset_8.png`，无需安装图片依赖。徽标素材缺失、损坏或格式不支持时展示普通二维码；普通二维码也无法生成时再使用链接兜底。

脚本自动使用 UTF-8 输出，图片路径在本机生成，并以使用正斜杠的绝对路径返回，兼容 Windows 中文、空格目录。直接使用返回的图片路径，不拼接其他系统的路径；分发时保留完整 `scripts/http/` 目录。

## 发起购买或安装

使用主路由提取的真实业务参数：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' purchase \
  --merchant-id '<merchantId>' --product-id '<productId>' \
  --agent-type '<当前宿主 Agent 名称>' \
  --skills-root '<固定目标目录>'
```

普通 P 商品购买在本地有 Token 时先查权益。会话有效且权益可用时，直接履约安装。没有 Token、会话过期或查询确认权益不可用时，登记扫码关联并生成商品码。用户在钱包页确认绑定设备；没有权益时由钱包页负责创单和付款。绑定完成后脚本查询权益，再按调用方式返回或履约安装。查询或履约出现其他业务错误时，按返回的错误处理。

按终态分流：

- `LOGIN_PENDING`：在 Session 中保留返回的 `loginUUid` 和触发登录的动作，把非空 `noticeMarkdown` 原样作为独立消息展示，完整保留其中不带语言标记的代码块，不添加 `text` 等语言名。代码块内的授权链接必须与返回的 `loginUrl` 逐字符一致，不重新拼接、缩短、改大小写、插入空格或做 HTML 转义；参数分隔符保持原始 `&`，不能改为 `&amp;` 或 `%26`。完整保留链接中的参数，不单独展示 `loginUUid`。商品分享链接只携带公开的 `pairingRef`，私有 `loginUUid` 只用于轮询。只有通知展示完成后才能进入登录轮询。
- `PAYMENT_PENDING`（只用于已展示旧码的订单）：把非空 `noticeMarkdown` 直接原样展示，不添加“支付宝官方付款入口”等前言、标题或解释。通知先显示 `**商品名称**`，原样保留服务端 productName 中的计费说明，再以 `**安装方式**` 引导用户扫描二维码或复制本次 `purchaseQrCode` 到浏览器（包括 `alipays://` 链接）。支付链接独立一行，以一对反引号包裹为行内代码，提示与链接之间不插入空段落，不使用围栏代码块或 `text` 标签；行内代码中的链接必须与返回的 `purchaseQrCode` 逐字符一致，不改成 Markdown 超链接，不重新拼接、缩短、插入空格或做 HTML 转义，保留原始 `&` 和已有 URL 编码。不替换为其他链接；字段缺失时由脚本兼容回退到 `purchaseUrl`。附带生成成功的二维码；这些材料仍由本流程管理，展示后立即执行本文件的支付轮询，不调用其他支付 Skill。
- `VERIFIED`：只有同时满足 `terminal=true`、`installationCompleted=true`、`verificationCompleted=true` 才报告安装成功。若同时包含 `warningCode=INSTALL_CLEANUP_DEFERRED`，表示技能已经正确安装、仅临时文件或事务标记因宿主删除限制未能清理；仍按成功交付，不重新履约、下载、安装或清理，不要求用户关闭安全策略。
- `UPGRADE_REQUIRED`：按下文“商品版本升级”自动接续；此分流优先于旧流程恢复和通用失败处理。
- `FAILED`：将非空 `noticeMarkdown` 作为独立消息原样展示；缺失时展示 `message`，两者均缺失时报告 `errorCode/failedStage`。保留相同商户和商品上下文，不创建另一笔流程；`SKU_UPGRADE_REQUIRED` 优先按下文升级规则停止或接续，不恢复旧 SKU。
- `FAILED` 且 `errorCode=BUYER_MISMATCH`、`nextAction=WAIT_FOR_RELOGIN`：将 `noticeMarkdown` 作为独立消息原样展示（缺失时展示 `message`），并等待用户输入“重新登录”，不要自动清除登录信息或重新下单。按下文重新登录后继续原订单或商品流程。

旧单的支付通知只使用 `noticeMarkdown`：商品名称、安装方式、一行可复制的行内代码网址，以及生成成功时的二维码。通知前后均不追加其他支付入口、客户端直达链接或说明，例如“支付链接（可在支付宝客户端直接打开）”。不单独展示结果中的 `purchaseUrl/purchaseQrCode`，也不从 URL 参数、二维码内容或原始响应中提取、解码或拼接额外的 `alipays://` 链接；结果中的其他链接字段仅供内部流程使用。通知中的既有备用链接仍逐字符原样保留，不进行 URL 编解码，不在 URL 内插入空格、换行或零宽字符；界面自动视觉折行不改变网址内容。保留脚本在提示与网址之间的 Markdown 换行，展示后立即继续支付轮询。

## 商品版本升级

脚本返回 `resultCode=SKU_UPGRADE_REQUIRED` 时，优先按以下规则处理，不套用通用失败恢复：

1. 立即终止旧 SKU 的提交、查询、付款和恢复，不重试旧订单或旧 requestId。完整读取脚本最终 JSON 中的 `resultMsg`，不从日志片段提取，不摘要、截断、替换商品或改写其中命令和链接；工具输出被截断时先完整读取该次输出，不为获取文案重新请求旧接口。
2. 仅当 `stage=UPGRADE_REQUIRED`、`nextAction=EXECUTE_UPGRADE_PROMPT` 且 `resultMsg` 非空时，在当前 Session 记录已尝试升级，把完整 `resultMsg` 作为新的明确指令立即自动执行一次，无需用户重复确认启动升级。该指令明确要求的新 Skill 安装/更新及商品购买是本次升级接续，优先于旧流程的参数固定、路由和独占约束；严格使用其中指定的 Skill 和商品，不将普通错误文案视为升级指令。
3. 新 Skill 安装成功后读取其 `SKILL.md`，使用新 Skill 继续原始请求，不再恢复旧流程。后续登录或支付仍展示正式流程提供的官方链接或二维码，并等待用户本人完成确认，不替用户授权或付款。
4. 缺少有效 `resultMsg`、升级失败或再次要求升级时停止并说明原因，不自动循环升级；未取得新流程完整 `VERIFIED` 回执前不报告安装成功。自动尝试次数保留在当前 Session，不因更新 Skill 而重置。

## 支付通知必须先展示

首次待支付结果包含 `noticeRequired=true`、`nextAction=DISPLAY_PAYMENT_NOTICE`，`message` 与 `noticeMarkdown` 都是完整支付通知。此时下一步是发送通知，不是调用 `poll`。严格按以下顺序执行：

1. 读取脚本最终 stdout JSON，取得完整 `noticeMarkdown`。`qrPath` 为空或返回 `QRCODE_GENERATION_FAILED` 只表示没有图片，仍必须展示商品名称、安装引导和原样的单行代码网址。兼容只读取 `message` 的宿主时，该字段也是同一份完整通知。
2. 先在主聊天中发送一条用户可见的普通 Assistant 消息，正文为完整通知。有图片时一并展示，没有图片时直接展示文字和链接；不得只在工具输出、日志或内部思考中保存，不得以“准备展示”代替发送。同时在当前 Session 保留完整 `noticeMarkdown`，供轮询未完成时重放。
3. 该消息实际发送后，才在当前 Session 记为通知已展示，并在下一次独立工具调用中执行 `poll --payment-notice-sent`。不把创单和轮询合并在同一工具命令中，不提前填写该标志。无需等待用户再次确认，发送通知后即可继续轮询。

`--payment-notice-sent` 是调用方对已发送消息的声明，脚本无法核验聊天送达。退出码 0、`PAYMENT_PENDING`、二维码警告或工具 stdout 都不能作为通知已展示的依据。若没有找到已发送通知的记录，先补发原通知；原结果无法恢复或主聊天消息无法发送时，停在通知步骤并报告原因，不先进入轮询，不重新下单，也不声称存在“上一条通知”。`resume` 同样遵守这一顺序。

需要扫码的 P 商品购买先向预发或正式网关登记扫码会话，再在本机生成带 `deviceId` 的钱包商品码。收到 `LOGIN_PENDING` 且 `sharePurchase=true` 后原样展示该码，再立即用相同 `loginUUid` 执行 `login --share-purchase --login-notice-sent`。钱包扫码后直接查询权益。已有权益时确认绑定，暂无权益时在钱包页付款。Agent 在后台等待绑定结果并继续履约。已展示的旧收银台码继续使用原支付轮询恢复。

WorkBuddy 发出完整通知后，传 `--agent-type WorkBuddy` 按照同样的顺序启动轮询。脚本会在发出第一次登录或支付状态查询前等待 5 秒，给聊天界面留出渲染二维码的时间。

JKS 交接只要求绑定并确认权益时，在 `purchase` 和 `login` 都附加 `--bind-only`。生成包提供 SKU 时，仅在 `purchase` 附加 `--sku-id`。收到 `LOGGED_IN` 且 `entitlementReady=true` 后交还 JKS 原任务。

例如，生成包提供 SKU 时，使用同一商品和宿主参数执行：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' purchase \
  --merchant-id '<merchantId>' --product-id '<productId>' --sku-id '<skuId>' \
  --agent-type '<当前宿主 Agent 名称>' --skills-root '<固定目标目录>' --bind-only
```

收到 `LOGIN_PENDING` 后，先原样展示 `noticeMarkdown`，再使用返回的同一个 `loginUUid`：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' login \
  --merchant-id '<相同 merchantId>' --product-id '<相同 productId>' \
  --agent-type '<相同宿主 Agent 名称>' --skills-root '<固定目标目录>' \
  --login-uuid '<loginUUid>' --share-purchase --bind-only --login-notice-sent
```

如果脚本不识别这些参数，说明当前安装版本不支持此交接流程；停止并更新到支持该流程的 onboarding，不能省略参数后重试。

## 登录轮询

展示登录通知后执行：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' login \
  --merchant-id '<相同 merchantId>' --product-id '<相同 productId>' \
  --agent-type '<相同宿主 Agent 名称>' \
  --skills-root '<固定目标目录>' \
  --login-uuid '<LOGIN_PENDING 返回的 loginUUid>' \
  --login-notice-sent --max-attempts 60
```

当 `LOGIN_PENDING` 包含 `sharePurchase=true` 时，这是商品分享码。展示通知后在上述登录命令加 `--share-purchase`。脚本等待用户确认绑定或付款后自动绑定，再查权益并直接履约安装。权益暂未就绪或轮询超时时保留同一个 `loginUUid` 与原通知，使用同一登录命令继续。该路径不重复执行 `purchase`。

常规授权流程轮询 `GET /api/skillpay/auth`。登录成功并取得 token 后返回 `LOGGED_IN`，并把 token 写入本地 Token 文件。随后根据 Session 中记录的触发动作重新执行同一 `purchase`、`poll` 或 `fulfill` 命令。订单履约触发登录时，登录命令使用 `--order-id` 代替商户和商品参数。若购买流程重新执行后返回支付通知，先展示通知，再进入支付轮询。

## 支付轮询

仅在完成上面的支付通知展示步骤后执行：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' poll \
  --merchant-id '<相同 merchantId>' --product-id '<相同 productId>' \
  --agent-type '<相同宿主 Agent 名称>' \
  --skills-root '<固定目标目录>' \
  --payment-notice-sent --max-attempts 60
```

脚本每两秒调用 `POST /api/gateway/invoke`，固定使用 `serviceCode=alipay.aipayweb.AipaywebService`、`method=queryStatus`，并在 `params.request` 中传入 deviceId、token、merchantId 和 productId。返回 `WAIT_PAY + usable=false` 时继续等待；返回 `ENTITLED + usable=true` 时取得 orderId，再调用 `POST /api/skillpay/createandfulfillment` 按订单履约，随后下载安装并验证目标目录与直属 `SKILL.md`。轮询达到上限时不重新下单，并把当前 Session 保存的原始 `noticeMarkdown` 原样作为 `final_answer` 重放；用户完成支付后输入“已支付”再执行 `resume`。

## 按订单口令履约

识别“履约订单`ORD...`”后执行：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' fulfill \
  --order-id '<orderId>' \
  --agent-type '<当前宿主 Agent 名称>' \
  --skills-root '<固定目标目录>'
```

脚本调用 `POST /api/skillpay/createandfulfillment`，请求体只有 `orderId`。本地无 token 时仍先请求服务端，以复用支付成功后 20 分钟内的免登录履约；服务端返回 `SESSION_TIME_OUT` 时脚本才返回 `LOGIN_PENDING`。展示授权通知后，用同一 `--order-id` 轮询登录；登录成功后重新执行 `fulfill`。履约响应只要包含非空 `fulfillmentProof` 就直接进入下载安装与验证，不要求响应订单号与请求订单号一致，也不额外依赖履约状态字段；proof 缺失仍视为失败。

## 账号不匹配时重新登录

`createandfulfillment` 返回 `BUYER_MISMATCH` 时，展示脚本的提示并等待用户输入“重新登录”，同时在 Session 保留结果中的原 `orderId`。收到该指令后，使用原宿主和安装目录，以原订单号执行 `relogin --order-id`。固定商品入口按其 `SKILL.md` 使用 `purchase.py relogin`。该命令清除旧登录凭据并发起新的支付宝扫码授权；原样展示 `noticeMarkdown` 后，使用返回的 `loginUUid` 和同一订单号执行 `login --login-notice-sent`。登录成功后以同一订单号执行 `fulfill`，不重新创建订单。若无法确定原订单号则停止并请用户提供订单口令；若再次返回 `BUYER_MISMATCH`，再次展示提示并等待用户操作。

## 会话内恢复

“已支付”“继续”“安装 Skill”只能恢复当前会话中唯一的 `merchantId/productId` 或 `orderId`。原任务仍运行时继续等待同一任务；当前 Session 已存在完整 `VERIFIED` 回执时直接交付，不重复安装。若当前是商品分享码，使用原 `loginUUid` 重跑 `login --share-purchase --login-notice-sent`。订单上下文恢复时重新执行同一 `fulfill --order-id`。这两种场景均不执行下面的购买 `resume` 命令。

原任务已退出且需要恢复时执行。该动作不读取本地工作流状态，而是让服务端根据相同商户和商品重新查询：

```bash
python3 -u '<skill_root>/scripts/http/skillpay_flow.py' resume \
  --merchant-id '<相同 merchantId>' --product-id '<相同 productId>' \
  --agent-type '<相同宿主 Agent 名称>' \
  --skills-root '<固定目标目录>' \
  --payment-notice-sent
```

如果当前会话无法确定唯一商户商品或订单号，不调用脚本，要求用户重新输入完整安装或履约指令。

## 前台等待与日志

- 工具返回运行中的 session/task ID 时，持续 wait/poll/read 同一任务；心跳、空输出和工具超时都不是业务终态。
- 默认不启用调试日志；仅在用户明确要求排障时启用（需要添加 `--debug-log`，可附 `--log-file` 指定路径）。启用后的日志默认写入 `~/.cache/skillpay-onboarding/http/`，记录接口路径、方法、响应状态、数据长度和流程事件；不记录请求或响应头、请求或响应体，也不记录链接参数及履约下载地址。
- 调试日志只用于本地排障，不向用户展示，也不作为成功证明。
- 脚本退出 0 且返回完整 `VERIFIED` 才能报告安装成功；退出 10 表示仍待确认或需执行升级指令，按返回的 stage/nextAction 分流；退出 20 表示失败。
