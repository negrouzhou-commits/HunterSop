# 候选人档案字段定义

## 基本信息（概况栏）

中文简历顶部常见一条连写的概况栏，例如：

```
在职，看看新机会  男33岁马尔代夫本科工作11年60k·24薪
```

必须逐项拆解：

| 字段 | 含义 | 上例取值 |
|---|---|---|
| `job_status` | 求职状态 | 在职，看看新机会 |
| `gender` | 性别 | 男 |
| `age` | 年龄 | 33岁 |
| `location` | 现居地/常驻城市 | 马尔代夫 |
| `degree` | 最高学历 | 本科 |
| `work_years` | 工作年限 | 11年 |
| `current_salary` | 当前薪资 | 60k·24薪 |

另：
- `name` 姓名：保留原文写法（「陈先生」「张三」「John Smith」），不加敬称、不音译。
- `current_title` 当前职位：优先取页面顶部标题正下方，其次取时间最新的「至今」那段。
- `current_company` 当前公司：同上。

## 求职意向 `job_intention`

| 字段 | 含义 | 示例 |
|---|---|---|
| `desired_title` | 期望职位 | 资深算法工程师 |
| `desired_city` | 期望城市 | 上海/杭州 |
| `salary` | 期望薪资 | 50-70K |
| `availability` | 到岗时间 | 一个月内 |

> 注意 `location`（现居地）与 `job_intention.desired_city`（期望城市）是两个不同字段，别混。

## 自我评价 `self_evaluation`

- 简历里「自我评价 / 个人简介 / 关于我」部分。
- **保留候选人原文**，不要改写缩写；换行可用 `•` 或分行。

## 摘要 `summary`

- AI 生成的一两句话概括，只陈述原文事实。
- 与 `self_evaluation`（原文）区分。

## 工作经历 `experience[]`

| 字段 | 含义 |
|---|---|
| `company` | 公司 |
| `title` | 职位 |
| `department` | 所在部门 |
| `start_date` / `end_date` | 起止时间（原文格式，如 "2015.07" / "至今"） |
| `team_size` | 下属人数/团队规模（如 "100"、"带 8 人团队"） |
| `salary` | 该段薪资（如原文出现，如 "60k·24薪"） |
| `highlights[]` | 职责与业绩要点 |

按时间倒序（能判断时）。

## 项目经历 `projects[]`

| 字段 | 含义 |
|---|---|
| `name` | 项目名 |
| `role` | 担任角色（负责人/核心开发等） |
| `description` | 一句话说明 |
| `highlights[]` | 要点 |

## 教育背景 `education[]`

| 字段 | 含义 |
|---|---|
| `school` | 学校 |
| `degree` | 学位/学历 |
| `major` | 专业 |
| `years` | 年份 |
| `school_tag` | 学校标签：统招 / 211 / 985 / 双一流 / 一本（**必须来自原文，不推断**） |

## 其它

- `skills[]`：技能列表。
- `languages[]`：语言能力（如「英语 CET-6」「日语 N1」）。
- `certifications[]`：证书（如 PMP、注册会计师）。
- `tags[]`：检索关键词（行业/职能/职级），≤10 个。
- `contact`：{ email, phone, wechat, other }，只填原文出现的。
- `page_type`：candidate（个人信息/简历）/ job（职位描述）/ company（公司主页）/ other。

## 容错约定

模型偶尔会把本该是字符串的字段返回成：
- **数字**（下属人数 `8`）→ 需自动转字符串。
- **列表**（学校标签 `["统招","211"]`）→ 需拼接成字符串 `统招、211`；空列表转空值。

`batch_api.py` 与 Hunter 的 `server/server.py` 都内置了这层容错。
