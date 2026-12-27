---
name: tasknote
description: 猎头侧任务记录 skill。把用户口语化的待办/跟进指令（如「请记录XXX，时间为XXX，对应案件XXX」）转成规范的 TaskNotes 任务文件（Obsidian frontmatter + 执行清单），统一写入 TaskNotes/Tasks/。当用户要记录待办、记跟进事项、写任务、加日程、提醒自己某事时使用。
license: MIT
compatibility: 纯文档处理，只写本地 markdown；不碰外部系统。
allowed-tools: Read Write Edit Glob Grep Bash
metadata:
  version: "1.0.0"
---

# tasknote — 待办/跟进事项记录

> 定位：把口语化指令落成**规范 TaskNotes 任务文件**，供 Obsidian TaskNotes 插件消费。
> 铁律：**只写任务文件，不代替人执行**；时间、案件、优先级必须从指令或上下文取，取不到就问，不编造。

## 输入

- 用户指令（自然语言）：形如「请记录XXX，时间为XXX，对应案件XXX」或「提醒我明天给粤传媒案 C13 发招呼语」。
- 案件档案目录 `案件/案件档案_*.md`：用于把「案件名」匹配到真实档案文件名，写进 `projects` 链接。

## 工作流

### Step 1 解析指令（提取四要素）

从用户话里提取：

| 要素 | 字段 | 取值规则 |
|---|---|---|
| **事项** | title / body | 用户说的核心动作，压缩成一句话标题 |
| **时间** | `due` 和/或 `scheduled` | 见下方「时间解析」 |
| **案件** | `projects` | 匹配 `案件/案件档案_*.md` 文件名，写 `[[文件名去扩展名]]` |
| **优先级** | `priority` | 见下方「优先级判定」；未提及默认 `normal` |

取不到的要素：**先看上下文**（当前案件、最近对话），仍取不到 → **问一句**，不猜。

### Step 2 时间解析（中文口语 → ISO 日期）

| 用户说法 | 解析为 |
|---|---|
| 明天 / 明日 | `scheduled: <今天+1>` |
| 今天 / 今日 | `scheduled: <今天>` |
| 后天 | `scheduled: <今天+2>` |
| 下周一 ~ 下周日 | 对应 `scheduled` 日期 |
| 本周五 / 这周五 | 本周五日期 |
| X月X日 / X号 | 当年对应日期（若已过则问是否明年） |
| X月X日下午3点 / 15:00 | `due`/`scheduled` 带时间，body 里注明具体时间 |
| 「尽快」「 ASAP 」 | 不设 due，priority 提为 high |
| 无时间词 | 不设 due/scheduled，进「未计划」视图 |

- `due` = 截止时间；`scheduled` = 计划执行时间。**日常待办通常只用 `scheduled`**（今天要做的事），`due` 留给「必须某日前完成」的节点。
- 时间含「点/分」→ 在 body 首行注明具体时间，并在 `reminders` 里加一条 `type: absolute` 或 `relative offset: PT0M`（对齐现有任务文件写法）。

### Step 3 案件匹配（projects 字段）

把用户说的案件名匹配到真实档案：

1. `Glob 案件/案件档案_*.md` 取全部档案文件名。
2. 用案件简称（如「粤传媒」「绵阳科创投」「三诺电子」）做**子串模糊匹配**。
3. 唯一命中 → `projects: ["[[<去掉 .md 的文件名>]]"]`。
4. 多命中（如「科创投」可能命中两个岗）→ 列候选问用户选哪个。
5. 零命中 → `projects` 留空，在 body 注明「案件待建档/待确认」，并提示用户先建档。

**禁止**编造档案名——`projects` 链接写错会让 Obsidian 图谱断链。

### Step 4 优先级判定

| 信号 | priority |
|---|---|
| 用户说「紧急/重要/尽快/今天必须」 | `high` |
| 电话/面试/offer/客户催办类 | `high` |
| 常规跟进/待触达 | `normal` |
| 用户说「有空再说/不着急」 | `low` |
| 未提及 | `normal` |

### Step 5 生成任务文件

**文件名**：`TaskNotes/Tasks/<动词开头的简短标题>.md`，例：`电话：粤传媒案C13首聊.md`、`发韩先生推荐报告给客户.md`。
- 已存在同名文件 → 不覆盖，在原文件追加一条执行清单或更新时间戳，问用户是否合并。

**Frontmatter 模板**（对齐现有任务文件格式）：

```yaml
---
status: todo            # todo | in-progress | done
priority: <high|normal|low>
scheduled: YYYY-MM-DD   # 有时间才写；无则省略
due: YYYY-MM-DD         # 仅「必须某日前完成」才写
projects:
  - "[[<案件档案文件名去扩展名>]]"
dateCreated: <ISO8601 +08:00>
dateModified: <ISO8601 +08:00>
tags:
  - task
id: <UUID>
---
```

**Body 模板**：

```markdown
# <标题>

> <一句话背景/来源，如「粤传媒案 C13 吴** 触达跟进」>

## 执行清单
- [ ] <具体动作 1>
- [ ] <具体动作 2>

## 备注
- <时间/对象/注意事项>
```

- `id` 用 `uuidgen` 生成。
- `dateCreated`/`dateModified` 用当前时间，格式 `YYYY-MM-DDTHH:MM:SS+08:00`。

### Step 6 写回与确认

- 写入 `TaskNotes/Tasks/<标题>.md`。
- 回复用户：文件路径 + 一句话确认（「已记录：X，时间 Y，案件 Z」）。
- 若该任务属于某案件的「跟进节点」，**提示**（不自动写）：「是否同步到案件档案 §7 跟进节点？」——案件档案更新由用户确认后执行或走 recruiting-orchestrator。

## Eval 自检（orchestrator 验收用）

1. frontmatter 字段齐全（status/priority/scheduled|due/projects/dateCreated/dateModified/tags/id），格式与现有任务文件一致；
2. `projects` 链接指向真实存在的档案文件（Glob 可命中），零编造；
3. 时间解析正确（今天/明天/下周X 等口语词已转 ISO）；
4. 优先级有依据，未提及时为 normal；
5. body 含执行清单，动作具体可执行；
6. 未覆盖同名文件（或已询问合并）；
7. 全程只写本地文件，无外部发送/承诺。
