---
name: recruiting-orchestrator
description: 猎头招聘流程主控 skill。负责「读案件档案 → 判断阶段 → 路由到对应 skill → Eval 验收 → 写回档案」的四步门禁，串联六阶段 SOP 的专用 skill。本身不生产内容，只做编排。当用户要"开始新案件""继续 [客户] [岗位] 案件""这个案件到哪一步了""下一步做什么""走招聘流程""写访谈提纲""电话沟通提纲""候选人初访提纲"时使用。
---

# 招聘流程主控（recruiting-orchestrator）

> 定位：**轻量主控**，只做编排、不生产内容；内容生产交给各专用 skill。
> 四步门禁：读档案 → 路由 → Eval → 写回。

## 四步门禁（每次调度前后执行）

1. **读档案**：定位案件档案 `案件档案_[客户简称]_[岗位简称]_[日期].md`，看已有/缺什么字段。
2. **路由**：按下方路由表判断当前阶段，调对应 skill（或提示该做的动作）。
3. **Eval 验收**：对照各 skill 的 Eval 逐条检查，不通过即驳回重做。
4. **写回档案**：把产出写回对应字段，标时间戳；提示下一步。

## 路由表（六阶段 → skill）

| 判断（看档案） | 阶段 | 调什么 |
|:--|:--|:--|
| 无档案 / 用户说「开始新案件」 | 启动 | 复制 `references/case-memory-template.md` 建新档案 |
| 有客户与岗位，缺岗位卡 | ① 岗位分析 | `job-card-builder` |
| 有岗位卡，缺候选池 | ③ 人岗匹配 | `match-scorer` |
| 有候选池，候选人要复试 | ④ 复试辅导 | `interview-prep` |
| 候选池里有人要打电话 / 用户要「提纲」 | ④ 沟通纪要（前置） | 读 `references/hunter-interview-outline.md` 出《访谈提纲》→ 通话后走 `comm-note-structurer` |
| 有沟通记录，缺沟通纪要 | ④ 沟通纪要 | `comm-note-structurer` |
| 决定推荐 | ⑤ 推荐报告 | `hunter-recommendation-report` |
| 面试 / Offer / 入职中 | ⑥ 跟进 | 直接写档案「跟进节点」表格（无需 skill） |
| 案件关闭 | ⑦ 复盘 | 读档案生成复盘（无需 skill） |

## 关键原则
- 每阶段输出是下阶段输入，信息必须传递，**禁止重复问用户背景**。
- 上游产出缺失 → 先补上游，不越级。
- 人工决策点（沟通、录用、谈薪）保留人工，AI 只给弹药。

## 开始新案件
1. 复制 `references/case-memory-template.md` 内容，新建 `案件档案_[客户简称]_[岗位简称]_[日期].md`。
2. 填入已知的客户与岗位信息（客户名、职位名、JD 原文或路径）。
3. 报告：已建档案，下一步是阶段① 岗位分析（调 `job-card-builder`）。

## 参考文件
| 文件 | 用途 |
|:--|:--|
| `references/case-memory-template.md` | 案件档案模板（开始新案件时复制） |
| `references/hunter-interview-outline.md` | **猎头访谈提纲模板**（阶段④ 前置：打电话前出 30 分钟提纲，通完回填第 5 节 4 字段） |
| `references/examples/访谈提纲_江开莉_C19_2026-12-17.md` | 访谈提纲实例（30 分钟版） |
