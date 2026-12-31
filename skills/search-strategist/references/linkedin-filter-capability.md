# LinkedIn 人搜筛选器能力表（2026-12-31 实测盘点 + 官方文档验证）

> 来源：阶段一冒烟实测 + 开源深读笔记验证 + [LinkedIn 官方帮助文档](https://www.linkedin.com/help/linkedin/answer/a525054)。
> 平台改版时重新盘点并更新本表 + 标日期。hlc 参数映射以 `hlc l-search --help` 为准。

## 一、筛选器入口

LinkedIn 已废弃独立的高级搜索页面，**所有筛选器统一通过 "All Filters" 条访问**：
1. 在搜索栏输入关键词
2. 点击顶部的 **People** 标签页
3. 点击 **All Filters** 条展开筛选面板

## 二、筛选器全景（2026-12-31 官方确认）

| 筛选器 | hlc 参数 | 语义 | 备注 |
|:--|:--|:--|:--|
| **人脉度数** | `--network F,S,O` | 连接程度（一度/二度/三度+） | `F`=1st, `S`=2nd, `O`=3rd+ |
| **位置** | `--city 深圳` | 当前/过往所在地 | 必须 URN（数字 id） |
| **当前公司** | `--company 华为` | 当前任职公司 | 必须 URN |
| **过往公司** | N/A | 历史任职公司 | hlc 未实现 |
| **学校** | N/A | 教育经历 | hlc 未实现 |
| **行业** | N/A | 所属行业（494 个） | hlc 未实现 |
| **个人资料语言** | N/A | 简历书写语言（中文/英文） | hlc 未实现 |
| **服务类别** | N/A | 服务专业类别（Web设计/SEO/法律等） | hlc 未实现 |
| **关键词** | `keyword` | 全文搜索 | 支持 Boolean |

> **关键发现**：LinkedIn 官方帮助文档确认的筛选器比我们最初实测的更完整，包括「服务类别」等。但 hlc 阶段一只实现了最核心的几个。

## 三、Boolean 运算符（Recruiter/Recruiter Lite）

| 运算符 | 说明 | 示例 |
|:--|:--|:--|
| **AND** | 返回包含**所有**关键词的结果（限流） | `programmer AND manager` |
| **OR** | 返回包含**任一**关键词的结果（加宽） | `sales OR marketing OR advertising` |
| **NOT** | 排除包含关键词的结果（排除） | `programmer NOT manager` |
| **""** | 精确短语匹配 | `"sales director"` |
| **()`** | 分组 complex queries | `engineer AND (java OR python)` |

**重要说明**：
- free 帐号支持 Boolean，但效果不如 Recruiter/Sales Navigator 稳定
- natural language 搜索**不支持**引号和 Boolean 运算符
- 精确匹配请用 Boolean search

## 四、配额与限制

| 配置项 | Free | Premium | Sales Navigator |
|:--|:--|:--|:--|
| 每搜索结果数 | ~250 | ~1000 | 2500+ |
| 每月搜索次数 | ~300 | ~1000 | 6000+ |
| 筛选器数量 | 基础 | 增强 | 50+（包括 function, seniority, years of experience 等） |

## 五、hlc 实现状态

### 已实现（阶段一）
| 筛选器 | 参数 | URN | 实现 |
|:--|:--|:--|:--|
| 关键词 | `keyword` | N/A | ✅ |
| 人脉度数 | `--network F,S,O` | N/A | ✅ |
| 位置 | `--city 深圳` | 需 URN | ✅（拒绝明文） |
| 公司 | `--company 华为` | 需 URN | ✅（拒绝明文） |

### 未实现（阶段二可选）
| 筛选器 | 说明 |
|:--|:--|
| 学校 | 需 URN，暂未实测 |
| 行业 | 494 个行业，需 URN |
| 个人资料语言 | 中文/英文 |
| 服务类别 | Web设计/SEO/法律等专业类别 |
| 当前/过往职位 | 需通过 job title 实现 |

## 六、容易踩的坑

1. **URN 映射表必填**：`city`/`company` 传明文会被静默忽略，返回全量结果。
2. **Natural language 不支持 Boolean**：想用引号/AND/OR/NOT 必须用 Boolean search 模式。
3. **Free 帐号限制多**：250 结果/次，筛选器少，建议用 Recruiter/Sales Navigator。
4. **All Filters 是唯一入口**：旧的 standalone advanced search page 已废弃多年。

## LinkedIn 官方帮助文档确认的筛选器列表

根据 [LinkedIn 官方帮助文档 a525054](https://www.linkedin.com/help/linkedin/answer/a525054)：

### All Filters bar 中的筛选器（9 个）：
1. **Degree of connections** - 人脉度数（1st/2nd/3rd）
2. **Locations** - 位置（当前/过往）
3. **Current company** - 当前公司
4. **Past company** - 过往公司
5. **School** - 学校
6. **Industry** - 行业
7. **Profile language** - 个人资料语言
8. **Service categories** - 服务类别
9. **Keywords** - 关键词

### 可用 Boolean 运算符（Recruiter/Recruiter Lite）：
- `AND` - 所有关键词都匹配（限流）
- `OR` - 任一关键词匹配（加宽）
- `NOT` - 排除关键词（排除）
- `""` - 精确短语匹配
- `()` - 分组 complex queries

### 重要说明：
- **Natural language 搜索不支持引号和 Boolean 运算符**
- 精确匹配请用 Boolean search 模式
- Free 帐号限制：250 结果/次，筛选器较少
- Sales Navigator 有 50+ 筛选器（包括 function/seniority/years of experience 等）

### 年龄/经验筛选器说明（2026-12-31 实测）

LinkedIn 的**免费/标准版本不提供直接的年龄筛选器**。通过 `hlc browser` 实测发现：

| 筛选器 | 状态 | 实现方式 |
|:--|:--|:--|
| **Years of Experience** | ⏳ 需 Sales Navigator | 仅 Sales Navigator 有 "Years of Experience" 筛选器 |
| **Seniority** | ⏳ 需 Sales Navigator | 仅 Sales Navigator 有 "Seniority" 筛选器（Entry/Associate/Senior/Director/Executive） |
| **Function** | ⏳ 需 Sales Navigator | 仅 Sales Navigator 有 "Function" 筛选器 |

**替代方案**：
1. **用 job title + company 组合**：如 `--job "总监" --company 互联网` 间接筛选经验
2. **用 years 参数（如果实现）**：如 `--years "5-10年"`（需确认 LinkedIn API 是否支持）
3. **用粗筛后人工核**：先搜再根据工作年限人工过滤

**hlc 实现状态**：
| 筛选器 | 参数 | URN | 实现 |
|:--|:--|:--|:--|
| 关键词 | `keyword` | N/A | ✅ |
| 人脉度数 | `--network F,S,O` | N/A | ✅ |
| 位置 | `--city` | 需 URN | ✅（拒绝明文） |
| 公司 | `--company` | 需 URN | ✅（拒绝明文） |
| 学校 | N/A | 需 URN | ⏳ 阶段二 |
| 行业 | N/A | 需 URN | ⏳ 阶段二 |
| 个人资料语言 | N/A | N/A | ⏳ 阶段二 |
| 服务类别 | N/A | N/A | ⏳ 阶段二 |
| 过往公司 | N/A | 需 URN | ⏳ 阶段二 |
| 年龄/经验 | N/A | N/A | ⏳ 阶段二 |
| 职级/职能 | N/A | N/A | ⏳ 阶段二 |
