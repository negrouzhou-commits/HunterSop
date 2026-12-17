# 推荐报告 7 模块结构 + JSON schema + 上游映射

> 格式严格复刻「凯文人才」模板（宋体 10.5 正文 / 14pt 加粗深蓝小标题 / 16pt 加粗深蓝大标题 / 待核实标红 C00000）。
> 内容 80% 是「组装」：从上游字段直接搬，只有个人总结措辞需要「生产」。

## 上游字段 → 7 模块映射

| 模块 | 内容来源 |
|:--|:--|
| 1 基本信息 | 候选人结构化档案（个人概况/求职意向/联系方式） |
| 2 教育经历 | 候选人结构化档案（education） |
| 3 工作经历（含汇总表） | 候选人结构化档案（experience） |
| 4 项目经历 | 候选人结构化档案（projects） |
| 5 个人总结 | `match-scorer` 核心亮点 + 5 维结论 → 反用成「面向客户的卖点」 |
| 6 待核实事项 | `match-scorer` 风险疑点 + 简历「待核实」字段 + 沟通纪要待核实项 |
| 7 匹配度小结 | `match-scorer` 5 维结论 + 录用建议 → 匹配/加分/待确认三段 |

## JSON schema（SKILL.md 输出、render_report.py 读取）

```json
{
  "header": {"company": "", "position": "", "headhunter": ""},
  "basic_info": {
    "photo": "<候选人证件照绝对路径>",
    "fields": [
      {"label": "姓名", "value": ""}, {"label": "性别", "value": ""},
      {"label": "年龄（岁）", "value": ""}, {"label": "最高学历", "value": ""},
      {"label": "籍贯", "value": "待核实"}, {"label": "现居城市", "value": ""},
      {"label": "婚育状况", "value": "待核实"}, {"label": "期望城市", "value": ""},
      {"label": "目前年薪（税前）", "value": ""}, {"label": "期望年薪（税前）", "value": ""},
      {"label": "职业状态", "value": ""}, {"label": "可到岗日期", "value": ""}
    ],
    "extra": [
      {"label": "职称证书", "value": "待核实"},
      {"label": "求职动机", "value": ""},
      {"label": "其他", "value": "1. …\n2. …"}
    ]
  },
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

- **基本信息**（模板版式：6 行 × 3 列 + 右上照片格）：
  - `photo`：候选人照片路径（从简历 PDF 抽图：`pdfimages -j -f 1 -l 1 简历.pdf out` 取第一页图），渲染时贴进右上纵向合并格（宽 3.8cm，高按比例）；没有就留空。
  - `fields`：**12 项，按模板顺序两两一行**——姓名/性别｜年龄（岁）/最高学历｜籍贯/现居城市｜婚育状况/期望城市｜目前年薪（税前）/期望年薪（税前）｜职业状态/可到岗日期。值不确定的填 `待核实`（自动标红）。
  - `extra`：3 个整行——职称证书 / 求职动机 / 其他。
  - **`其他` 写法（对照模板）**：`value` 以 `\n` 开头 → 首行只显示「其他：」；第二行一句总述 + 「主要如下：」；随后 `1、` `2、` `3、` `4、` 分条（用 `\n` 分隔，一条一行）。例：`"\n7 年 5 个月生物医药企业传播，……主要如下：\n1、……\n2、……\n3、……\n4、……"`
  - 兼容旧写法：`basic_info` 传 list 时仍按旧版 3 列平铺渲染（无照片格）。
- **个人总结（summary）**：面向客户的卖点分组，**至少 4 组**——①经验对口 ②核心成果 ③能力特长（可多组）④意向/地点匹配。每维 `title` + `points`（1.2.3.）。
- **待核实事项（pending_verification）**：编号列表，每条是"要跟候选人/客户确认什么"。来源：风险疑点 + 简历待核实字段 + 沟通纪要。
- **匹配度小结**：`matched`（匹配点）/ `bonus`（加分点）/ `pending`（待确认点）三段。
- **编号（模板版式）**：个人总结各组按「一、二、三…」编号（title 里已带「一、」则不重复加）；`pending_verification` 与 `match_conclusion` 接在其后，动态续编为「五、待核实事项」「六、与本岗位的综合匹配度小结」（不是独立标题）。

## 渲染说明

- `scripts/render_report.py` 读 JSON，输出 docx，**「待核实」字样自动标红**（无需在 JSON 里标）。
- 跑法：`python3 scripts/render_report.py --json report.json --out 推荐报告.docx`。
