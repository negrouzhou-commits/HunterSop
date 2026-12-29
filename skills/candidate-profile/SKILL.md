---
name: candidate-profile
description: 把候选人简历（本地 PDF/DOCX/MD、公开网页 URL、粘贴文本、或浏览器插件抓取的原始内容）结构化成统一格式的候选人档案 Markdown。当用户要求「整理简历」「提取候选人信息」「把简历结构化成档案」「抓取候选人页面存成档案」「批量整理简历文件夹」时使用。字段覆盖中文简历常见板块：个人概况（性别/年龄/学历/现居地/工作年限/当前薪资/求职状态）、求职意向、自我评价、工作经历（公司/职位/部门/起止/下属/薪资/业绩）、项目经历、教育（含学校标签 统招/211）、技能、语言、证书、联系方式。
license: MIT
compatibility: 读取 DOCX 需 macOS 自带 textutil；批量处理需 python3 与 scripts/batch_api.py 的依赖。
allowed-tools: Read Write Edit Bash Glob Grep WebFetch
metadata:
  version: "1.0.0"
---

# Candidate Profile（候选人档案结构化）

## Overview

把任意来源的简历内容整理成**统一结构**的候选人档案 Markdown。核心约定：

- **只提取原文真实出现的信息**，严禁编造或猜测；缺失字段留空，不要用「未知」占位。
- 中文简历的概况栏常是**连写无空格**的，例如 `男33岁马尔代夫本科工作11年60k·24薪`，必须逐项拆解，不能漏。
- 「自我评价」保留候选人**原文**，不要大幅改写。
- 「摘要」是 AI 生成的一两句话概括，与「自我评价」区分开。

## 何时使用

- 用户给一份简历（PDF/DOCX/MD/TXT/粘贴文本），要结构化 / 整理成档案。
- 用户给一个公开网页 URL（公司官网、招聘页、公开简历），要存成档案。
- 用户要用浏览器插件抓候选页面，抓完的原始内容要整理成档案。
- 用户要批量整理一个简历文件夹（如 `侯选人简历/`）。

## 输入来源与读取方式

| 来源 | 怎么读 |
|---|---|
| 本地 PDF | 用 **Read 工具**直接读（支持 PDF，可指定 pages） |
| 本地 DOCX | `textutil -convert txt -stdout "文件.docx"`（macOS 自带，零依赖） |
| 本地 MD / TXT | 用 **Read 工具**直接读 |
| 公开网页 URL | 用 **WebFetch** 抓正文 |
| 插件抓取的原始内容 | Read `candidates/_raw/*.md`（浏览器插件抓登录页后自动保存） |

> **登录态页面**（LinkedIn、猎聘/liuipin 候选人主页）插件能力见文末「与网页抓取工具配合」。Claude 命令行无法带登录 cookie，必须靠浏览器插件先抓，再处理 `_raw`。

## 字段定义

详细字段与示例见 `references/fields.md`。速览：

```
基本信息：name 姓名 / current_title 当前职位 / current_company 当前公司 / location 现居地
         / gender 性别 / age 年龄 / degree 最高学历 / work_years 工作年限
         / current_salary 当前薪资 / job_status 求职状态
摘要：summary（AI 概括，一两句）
求职意向：job_intention { desired_title 期望职位, desired_city 期望城市, salary 期望薪资, availability 到岗时间 }
自我评价：self_evaluation（保留原文）
工作经历：experience[] { company, title, department 部门, start_date, end_date,
                        team_size 下属人数, salary 薪资, highlights[] 职责业绩 }
项目经历：projects[] { name, role 角色, description 一句话说明, highlights[] }
教育背景：education[] { school 学校, degree 学位, major 专业, years 年份, school_tag 学校标签(统招/211/985/双一流) }
技能：skills[]   语言：languages[]   证书：certifications[]   标签：tags[]（行业/职能/职级，≤10个）
联系方式：contact { email, phone, wechat, other }
页面类型：page_type（candidate 候选人 / job 职位 / company 公司 / other 其他）
```

## 输出模板

按以下结构输出（frontmatter + 正文章节），缺的字段/章节整块省略，不留空标题：

````markdown
---
类型: 候选人
姓名: 张三
当前职位: 高级算法工程师
当前公司: 某科技公司
地点: 北京
性别: 男
年龄: 33岁
学历: 硕士
工作年限: 8年
当前薪资: 40k·15薪
求职状态: 在职，看看新机会
来源: https://...
抓取时间: 2026-12-09 15:30:00
标签: AI, 算法, 推荐系统, 北京
---

# 张三 — 高级算法工程师

> 当前公司：某科技公司　|　北京

## 摘要
（一两句概括）

## 求职意向
- 期望职位：...
- 期望城市：...
- 期望薪资：...

## 自我评价
（候选人原文）

## 工作经历

### 高级算法工程师 / 某科技公司 (2022 — 至今)
> 部门：算法部　|　下属：5 人　|　薪资：40k·15薪
- 职责/业绩要点

## 项目经历

### 推荐中台建设（负责人）
一句话说明
- 要点

## 教育背景
- 清华大学　硕士　计算机　2015 - 2018（统招、211、985）

## 技能
机器学习, 深度学习, Python

## 联系方式
- 邮箱：...
- 电话：...

## 语言与证书
- 语言：英语 CET-6
- 证书：PMP
````

## 处理流程

1. 判断输入来源，用上表对应方式读出全文。
2. 按字段定义逐项提取，**先判断 page_type**。
3. 概况栏（性别/年龄/学历/工作年限/薪资/求职状态）**逐项拆解**，连写也要拆。
4. 按输出模板组织，缺的整块省略。
5. **保存**：写入 `candidates/`（或用户指定目录），文件名 `YYYY-MM-DD_HHMMSS-姓名-当前公司.md`（无姓名则用 `日期-page_type`）。
6. 向用户报告保存路径 + 一句话摘要。

## 批量处理

- **轻量**：逐个 Read → 逐个按模板生成 → 逐个保存。适合几十份以内。
- **脚本模式**（需 API key）：`python3 scripts/batch_api.py <目录> --out candidates/`，自带完整字段 schema，可独立使用。详见 `scripts/README.md`。

## 与网页抓取工具配合（Hunter 项目）

- 浏览器插件 + 本地服务位于 Hunter 仓库根（`extension/` + `server/`；本仓库克隆到哪就在哪，默认随本 skill 安装包分发，不再依赖绝对路径）。
- 服务已注册为常驻后台服务（macOS launchd / Windows 开机自启），**用户无需手动启动**，只需在浏览器点图标。
- 流程：浏览器点图标抓当前页 → 服务清洗噪音 → 结构化 → 档案落 `candidates/`（文件名 `日期-姓名-公司.md`），原始内容落 `candidates/_raw/`。
- 若 `_raw` 已存在但档案不全，用本 skill 重新处理 `_raw` 原文即可补齐字段。
- **注意**：`_raw` 才是带上概况栏的完整原文；已生成的档案是结构化后的，可能缺原始未保留的项。
- **⚠️ 猎聘细抓原文必须先剥页眉再喂 LLM（2026-12-25 车泰斗私域案教训）**：`hlc resume` 抓的 text 开头带页眉噪音（「猎场福利站 / <猎头账号名> / 你好，<账号名> / 我的主页…安全退出」导航段），LLM 会把**猎头账号名当候选人姓名**，同时污染 H1 标题与摘要首句（当天 65 份中 25 份串成「周华海」）。转换 raw→txt 时从「中文简历」或「简历编号」起截取（`scripts/convert_raw_to_txt.py` 已内置）。修此类污染的纪律：**全文 grep 残留清零才算修完**（H1、摘要、frontmatter 三处都要查），且优先修数据源头（转换/抓取层），不在下游产物反复打补丁。

## 与下游 skill 的衔接（轻融合）

本 skill 的输出（`candidates/*.md` 结构化档案）是猎头流程的**上游输入**，可直接交给下游 skill，无需手动转格式：

- `match-scorer`：把「候选人档案 + 岗位卡」做人岗匹配，输出候选人池条目。
- `hunter-recommendation-report`：把「档案 + 沟通纪要 + 岗位卡」组装成推荐报告 docx。
- `comm-note-structurer`：把沟通录音/笔记整理成结构化沟通纪要。
- `recruiting-orchestrator`：主控，按阶段把上述 skill 串起来。

**典型用法（用户在 Claude Code 里只需一句话）**：
- 「读 candidates 里刚抓的那份档案，按 XX 岗位卡做匹配」→ 触发 match-scorer。
- 「用这份档案和沟通纪要出推荐报告」→ 触发 hunter-recommendation-report。

> 定位「刚抓的那份」：`candidates/` 下按修改时间最新的 `*.md`（排除 `_raw/`、`_old/`）。
> 本 skill 只负责「把简历变成干净的结构化档案」；是否继续匹配/推荐由用户决定或由 recruiting-orchestrator 编排。

## 注意事项

- 登录页抓取只能走浏览器插件；纯命令行抓不到登录后内容。
- 学校标签「统招/211/985/双一流」必须来自原文，不要自己推断。
- 「性别」若只从「张先生/李女士」这类称谓推断，要在报告里说明是推断而非原文。
- 数字类字段（下属人数、工作年限）允许是字符串，不要强制转数字。
