# LinkedIn 人搜筛选器能力表（2026-12-31 实测盘点）

> 来源：阶段一冒烟实测 + 开源深读笔记验证。
> 平台改版时重新盘点并更新本表 + 标日期。hlc 参数映射以 `hlc l-search --help` 为准。

## 一、搜索框（URL 参数）

| 框 | hlc 参数 | 匹配语义 | 词块逻辑 | 备注 |
|:--|:--|:--|:--|:--|
| **关键词** | `keyword`（位置参数） | **简历全文** | 空格分隔 AND（LinkedIn 默认） | 噪音大；`--kws` 未实现（暂只支持位置参数） |

## 二、Facets（URL 查询参数，AND 逻辑）

### 数字 URN 型（必须传数字 URN，明文被静默忽略）

| 行 | hlc 参数 | 语义 | URN 示例 | 状态 |
|:--|:--|:--|:--|:--|
| **当前位置** | `--city 深圳` | geoUrn（城市数字 id） | `102890883`（深圳） | ⚠️ **URN 映射表需首次搜索后回填** |
| **现公司** | `--company 华为` | currentCompany（公司数字 id） | `10053643`（华为） | ⚠️ **URN 映射表需首次搜索后回填** |

> **发现 4（最大陷阱）**：LinkedIn facet **只认数字 URN**，传明文「深圳」不报错，**返回未过滤的全量结果**。hlc 参数层校验：
> - 数字直接通过（`102890883` → `geoUrn`）
> - 明文查映射表，查不到直接 `UrnValidationError` 拒绝导航
> - 回执记 `requested_filters` / `applied_filters` 供 gate check 对账

### 单值枚举型（token 校验）

| 行 | hlc 参数 | 已见值 | 语义 | 状态 |
|:--|:--|:--|:--|:--|
| **人脉度数** | `--network F,S,O` | F/S/O | connectionOf（一度/二度/三度+） | ✅ `F`=一度, `S`=二度, `O`=三度+<br>非法 token 直接报错不导航 |

## 三、分页与配额（2026-12-31 实测）

| 配置项 | 值 | 说明 |
|:--|:--|:--|
| 每页卡片数 | **10** | vs 猎聘 30 |
| 顶部结果上限 | **1000** | 翻页到 100 卡后不再增加 |
| 最大 pages | **10** | 硬上限（`--pages 11` 仍只取 10） |
| 节流信号 | 429 / 999 | 999 = LinkedIn 的「Request denied」<br>带 `Retry-After` 头则按其秒数退避 |

## 四、个人页细抓（`hlc l-profile`）

| 配置项 | 说明 |
|:--|:--|
| 每页卡片数 | n/a（单人） |
| 段落懒加载 | experience/education/skills/certifications 各自需「Show more」或滚动展开 |
| skills 默认展开 | ~20 滚轮才全（可配 `search.max_expand_clicks`） |
| 完整性标记 | 读到一半被节流 → `list_incomplete` 标记 |

## 五、拦截与风控

| 场景 | URL 路由 | hlc 行为 |
|:--|:--|:--|
| **未登录** | `/login` | 返回 `未登录` 错误 |
| **认证墙** | `/authwall` | 返回 `被 authwall 拦截` 错误（需登录） |
| **验证码** | `/checkpoint` `/challenge` | 触发 `risk.stop` + 节流冷却（30-60min） |
| **账号受限** | `/login-restriction` | `account_restricted=true` 双轨状态，仅人工解除 |
| **节流** | HTTP 429 / 999 | 节流监听器记录证据 → 回执 `throttle_events` |

## 六、容易踩的坑

1. **URN 映射表必填**：`city`/`company` 传明文会被静默忽略，返回全量结果。首次搜索后从结果 URL 的 `geoUrn=` 摘出数字 id 回填进 `config/hlinkedin.json` 的 `search.geo_urns`。

2. **network facet 语义**：
   - `F`=一度（1st）
   - `S`=二度（2nd）
   - `O`=三度+（3rd+）
   - 无效 token（如 `X`）直接报错，不导航

3. **空页 vs 拦截页难区分**：LinkedIn 的空页指纹是 `<!DOCTYPE html>\n\n<!---->`，和被拦截页类似。判断逻辑：
   - `count_dom < 10` 且 URL 正常 → 真末页
   - `count_dom < 10` 且 URL 是 `/authwall`/`/checkpoint` → 被拦截

4. **`/in/<slug>` 是句柄**：LinkedIn 的 res_id_encode，对应猎聘 `res_id_encode`。slug 格式：`[A-Za-z0-9._%-]{3,}`

## 七、hlc 命令映射

| 猎聘命令 | LinkedIn 命令 | 说明 |
|:--|:--|:--|
| `hlc search` | `hlc l-search` | 参数同构（关键字、城市、公司、network、pages） |
| `hlc resume` | `hlc l-profile` | 个人页细抓 |
| `hlc greet` | `hlc l-greet` | 打招呼（只填不发） |
