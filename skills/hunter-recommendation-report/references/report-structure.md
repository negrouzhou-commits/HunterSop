# 推荐报告 7 模块结构 + JSON schema + 上游映射

> 格式严格复刻「凯文人才」模板（宋体 10.5 正文 / 14pt 加粗深蓝小标题 / 16pt 加粗深蓝大标题 / 待核实标红 C00000）。
> 内容 80% 是「组装」：从上游字段直接搬，只有个人总结措辞需要「生产」。

## 上游字段 → 7 模块映射

| 模块 | 内容来源 |
|:--|:--|
| 1 基本信息 | `candidate-profile` 档案（个人概况/求职意向/联系方式） |
| 2 教育经历 | `candidate-profile` 档案（education） |
| 3 工作经历（含汇总表） | `candidate-profile` 档案（experience） |
| 4 项目经历 | `candidate-profile` 档案（projects） |
| 5 个人总结 | `match-scorer` 核心亮点 + 5 维结论 → 反用成「面向客户的卖点」 |
| 6 待核实事项 | `match-scorer` 风险疑点 + 简历「待核实」字段 + 沟通纪要待核实项 |
| 7 匹配度小结 | `match-scorer` 5 维结论 + 录用建议 → 匹配/加分/待确认三段 |

## JSON schema（SKILL.md 输出、render_report.py 读取）

```json
{
  "header": {"company": "", "position": "", "headhunter": ""},
  "basic_info": [{"label": "姓名", "value": ""}, {"label": "性别", "value": "待核实"}],
  "education": [{"period": "", "school": "", "major": "", "degree": ""}],
  "work_summary": [{"period": "", "company": "", "title": ""}],
  "work_experience": [
    {"period": "", "company": "", "title": "", "company_intro": "", "location": "",
     "industry_salary": "", "duties": [""], "achievements": [""], "leave_reason": ""}
  ],
  "projects": [{"name": "", "role": "", "result": "", "company": "", "time": ""}],
  "summary": [{"title": "一、…", "points": ["1. …", "2. …"]}],
  "pending_verification": ["1. …", "2. …"],
  "match_conclusion": {"matched": [""], "bonus": [""], "pending": [""]}
}
```

## 字段口径

- **基本信息**：值不确定的字段，`value` 直接填 `待核实`（渲染时自动标红）。
- **个人总结（summary）**：面向客户的卖点分组，**至少 4 组**——①经验对口 ②核心成果 ③能力特长（可多组）④意向/地点匹配。每维 `title` + `points`（1.2.3.）。
- **待核实事项（pending_verification）**：编号列表，每条是"要跟候选人/客户确认什么"。来源：风险疑点 + 简历待核实字段 + 沟通纪要。
- **匹配度小结**：`matched`（匹配点）/ `bonus`（加分点）/ `pending`（待确认点）三段。

## 渲染说明

- `scripts/render_report.py` 读 JSON，输出 docx，**「待核实」字样自动标红**（无需在 JSON 里标）。
- 跑法：`python3 scripts/render_report.py --json report.json --out 推荐报告.docx`。
