# 竞争情报：开源 talent mapping / sourcing 项目拆解

> 来源：2026-12-27 对 GitHub 开源项目的深度调研，提取可借鉴做法。
> 三个项目：recruiting-copilot（中国平台数据源）、SourcingCompass（挖角可行性信号）、Mapping-Skill（多渠道候选人发现）。

---

## 一、recruiting-copilot（Viy1204）— 市场盘点报告范式

### 核心定位
不是「人找人」，而是**岗×市场粒度的盘点报告**——回答「这个岗位在市场上长什么样、能从哪挖、值不值得挖」。

### 可借鉴做法

#### 1. 三档产物分层
- **必出**：本地 markdown 报告（唯一事实源）
- **可选**：飞书云文档（对外/脱敏版）
- **可选**：HTML 扫读版（跨岗一览 board + 可推进候选卡片）
- **借鉴**：Hunter 推荐报告是「人×岗」粒度，缺「岗×市场」粒度盘点；可加一个「市场盘点报告」模板。

#### 2. 报告骨架四段式
```
顶部：全局观察与结论摘要 + 可推进候选一览（跨岗）
每岗一节：分布数据（年龄/年限/薪资中位/本科率/目标公司命中）
        → 市场观察（带证据+可信度）
        → 可推进名单表
        → 招聘动作
三、预算与门槛取舍（给老板的决策点）
四、渠道方法论 + 附：候选汇总+数据文件路径+局限声明
```
- **借鉴**：尤其第 3 节「预算与门槛取舍」是给客户决策的钩子，可直接抄进 `hunter-recommendation-report` 扩展。

#### 3. 15 列 mapping CSV schema
```
姓名,岗位,公司,Tier,城市,年龄,年限,学历,薪资,命脉信号,代表项目/背景,作品/案例,AI应用,可招性,来源,rid/备注
```
- **借鉴**：`可招性`（现居=可直招/临近=需 relocate 阻力小/异地=需猎头）和 `命脉信号` 是猎头特有维度，可直接进 `candidates/_lists/` 结构化输出。

#### 4. 薪资归一化函数（6 行代码）
```python
def sal_mid(s):
    m = re.search(r'(\d+)\s*-\s*(\d+)\s*[Kk]', s or '')
    if m: return (int(m.group(1))+int(m.group(2)))/2
    m = re.search(r'(\d+)\s*[Kk]', s or '')
    return int(m.group(1)) if m else None
```
- **借鉴**：Hunter 候选池薪资字段目前是自由文本，缺统一归一化；可直接进 `hunter-cli` 或 skill 脚本。

#### 5. 渠道能力对照表
| 渠道 | 角色 |
|---|---|
| Boss 人才库全国搜索（不限职位） | 目标公司直挖主力 |
| Boss 按岗 recommend | 办公城市本地「可直招层」画像 |
| Boss 在线简历 preview | 深挖补充，**每日查看限次** |
| 猎聘 search --json | 看分布统计，字段最全 |
| 猎聘 resume <rid> | **深挖主力，无限次** |
- **借鉴**：把「广度取数」和「深挖」显式拆成不同渠道不同配额。

#### 6. 猎聘/Boss 适用边界（踩坑记录）
- 猎聘**不支持按公司精确定向**——「公司名+岗位词」是松散全文匹配；只能按 `current_title` 关联度正则过滤
- Boss 搜索页**必须先确认岗位下拉=「不限职位」**，否则被锁在某岗类里搜出错岗的人
- 快速连续调用返回空 → `sleep 3~4s`
- 猎聘境外 IP 拦截 `/secure/intercept-abroad-ip`
- **借鉴**：Hunter `hlc search` 已有类似坑记录，但「猎聘不能按公司搜」这条对 `search-strategist` 公司定向策略是直接警示。

#### 7. 深挖三类假信号
- **短任期贴金**（名企 1–2 个月）
- **方向漂移**（期望岗≠现岗）
- **年龄超线/方向错位**
- **借鉴**：`match-scorer` 缺「列表→深挖→剔除假信号」的显式步骤；`interview-prep` 可复用这三类假信号作为面试追问触发器。

#### 8. 每岗统计输出指标清单
`n、薪资中位/区间、年龄中位、年限中位、本科+率、本地/临近/异地计数、Tier 命中(S/A/B)、代表样本清单`
- **借鉴**：Hunter 案件档案「搜索迭代」节目前只有命中数/跳过率，缺市场结构指标；这 8 项可作为 mapping 报告的固定 KPI。

#### 9. 地域两层盘
- 以办公城市为中心：①本地/临近（relocate 阻力小，可直招）②异地（需 relocate/猎头）
- **借鉴**：岗位卡红线已有坐班要求，但候选池没有「可招性」独立维度；这是把「能不能要」和「值不值得要」分开。

#### 10. 结论建立在足够样本上（反全称判断陷阱）
- 说「这岗没合适的/全是某类人」前，必须先把低于门槛、低薪、边缘候选也深挖过
- **借鉴**：`match-scorer` 的「淘汰」建议目前基于单简历；这条是防「过早下结论」的元规则，可写进 skill 的 Eval 标准。

---

## 二、SourcingCompass（Manubarki）— 挖角可行性信号

### 核心定位
先把**公司层的挖角可行性信号**结构化，作为排序依据，再去找人。不是「人找人」，是「公司找人」。

### 可借鉴做法

#### 1. 三层信号架构：AI 猜 → [Confirmed]/[Signal] 分级 → 实锤 enrichment
- LLM 生成 poachability 时必须给每条 signal 标 `[Confirmed]`（具体报道的事实）或 `[Signal]`（推断模式）
- 可选接 Crustdata / 同花顺 / IT桔子 类 API 拉真实 headcount 增长率和 funding round，把实锤信号**前置**
- **借鉴**：sourcing-scout 四类信号（在招/组织变动/技术栈/人才流向）都是 AI/搜索推断，没有「可信度分级」也没有「可选的实锤 enrichment」。可直接搬：
  - 每条信号强制前缀 `[Confirmed]` / `[Signal]` / `[推断]`
  - 把公司信号当成可升级的对象：先 AI 出，跑一次 enrichment API 再回填 verified 信号

#### 2. Poachability 7 类封闭枚举分类
`Layoffs / Restructuring / Acquisition / Funding Stress / Hiring Freeze / Stock Decline / Growth Stall`
- **借鉴**：sourcing-scout 现在是自由文本「裁员/扩张/融资」信号。封闭枚举能让跨公司横向对比、统计「哪类信号最有效」变得可行，也方便在案例复盘里回填命中率。可扩展中文版枚举：`裁员 / 重组 / 被收购 / 融资紧张 / 冻结招聘 / 股价下跌 / 增长停滞 / 高管离职 / 期权水下`。

#### 3. 三维分开打，不合并成单分
- 每个 target company 同时有三个独立 0-100 分：`confidence`（技能匹配度）/ `talentDensity`（人才浓度）/ `poachability`（可挖度）
- 原则：「70% relevance + 85% poachability > 95% relevance + 30% poachability」
- **借鉴**：sourcing-scout 的排序口径是「按同一道工程题排」，没显式权重。可加「优先级建议」列：`poachability ≥ 70 且 relevance ≥ 60` 的排最前，`relevance ≥ 90 但 poachability ≤ 30` 的标「难挖，需长期养」。

#### 4. 期权/股权信号（SourcingCompass 空白，我们的差异化）
- Stock Decline 是 category 之一，但**没有任何代码去查股价、期权水下、vesting schedule**
- **借鉴**：我们做得比它好——猎头中文场景里期权/股权信号更关键（A 股期权、港股 RSU、美元期权水下）。建议 sourcing-scout 加：
  - 「期权水下信号」搜索式：`[公司名] 期权 OR 股权 OR RSU OR 限售 解禁 OR 流通`
  - 「融资估值倒挂」（最后一轮估值 < 上一轮）作为强信号
  - 「距上次融资时间」字段，>18 个月无新融资 = funding stress 信号

#### 5. Headcount 增长作为 growth/stall 的实锤代理
- 具体阈值：`growth3m <= -5%` → 裁员实锤；`0 <= growth3m < 2%` → 招聘停滞；`growth1y >= 15%` → 快速扩张
- **借鉴**：把「组织变动」信号从「搜新闻」升级为「看数据」——脉脉/LinkedIn 员工数趋势、招聘网站在招岗位数环比、IT桔子融资后员工数披露。

#### 6. Adjacent + Wildcard 两层扩展
- 固定输出 4 家「Adjacent Talent Pools」（技能可迁移的非直接竞品）+ 3 家「Wildcard Bets」（刻意反直觉，banned 名单排除 FAANG）
- **借鉴**：sourcing-scout 现在只有「目标公司清单」。可加两档：
  - Adjacent：做相邻模块的公司（比如目标岗做 RTOS，adjacent 是做嵌入式 Linux 的公司）
  - Wildcard：反直觉但技能重叠的公司，配 banned list 防止 LLM 总给 FAANG

#### 7. Level Equivalent 字段
- 每个公司给出「该公司内部职级等价物」（如 `L5 / Staff`、`IC4`），因为不同公司职级命名不同
- **借鉴**：岗位卡有职级要求，但寻访时不知道目标公司内部叫法。加 `levelEquivalent` 字段能让搜索词更准（搜 `site:linkedin intitle:"IC4"` 比 `intitle:"Senior"` 准）。

#### 8. likelyProfile 一句话画像
- 每个 target company 配一句「在这个公司做这个角色的人长什么样」（80 字内）
- **借鉴**：sourcing-scout 输出的是公司表，没有 per-company 的「典型画像」。可加一列 `画像`（80 字内），例如「前大疆嵌入式，做过运动控制，有开源硬件贡献」。

#### 9. Intake Agent → ICP → JD 两阶段
- 不是直接让 LLM 猜，而是先跑一个「模拟猎头和 hiring manager 的 intake call」聊天 agent，问 9 个固定话题，攒够后 finalize 出结构化 ICP + JD
- **借鉴**：岗位卡是直接从 JD 拆。SourcingCompass 的 intake agent 相当于「先帮客户把 brief 问清楚再拆卡」。可在 job-card-builder 前加一个可选的 intake 模式——当客户 brief 模糊时，先追问再出卡。

#### 10. searchKeywords 与 mustHaves 分离
- `mustHaves` 是给人看的完整资质（含软技能、年限、学历），`searchKeywords` 是给搜索引擎用的严格字段——最多 5 个、每个 1-3 词、必须是简历上真实出现的词、禁止软技能和年限短语
- **借鉴**：岗位卡的「搜索式」是从 must-haves 推的，没有显式分离。可把「面试验证用的完整资质」和「搜索用关键词」在岗位卡里拆成两个字段。

#### 11. Seniority 双向过滤（must + block）
- 每个 seniority 有 `must` 关键词（必须出现）和 `block` 关键词（出现即淘汰）
- **借鉴**：match-scorer 的职级匹配是定性的。这套 must/block 关键词表可以直接翻译成中文职级（初级/中级/高级/资深/专家/总监/VP），用于候选人简历的硬过滤。

---

## 三、Mapping-Skill（16Miku）— 多渠道候选人发现

### 核心定位
从学术社区和 GitHub 网络发现 AI 研究者，做华人识别/分类/去重/邮件触达——与 Hunter 链路的 sourcing-scout（映射）和 outreach-playbook（触达）在语义上高度重叠，但**数据源和触达渠道完全不同**。

### 可借鉴做法

#### 1. GitHub 社交网络挖掘（高优先）
- 从种子用户的 `following`/`followers` 列表遍历整个研究者社交圈
- 三层数据拼装：
  - Layer 1 `GET /users/{user}`：name/bio/email/company/location/blog/twitter_username
  - Layer 2 `GET /users/{user}/social_accounts`：LinkedIn/Scholarly 等社交链接
  - Layer 3 同名仓库 README：很多研究者把 Scholar/LinkedIn/知乎/B站链接放 Profile README 里
- 正则库：`scholar.google.*` / `linkedin.com/in/` / `zhihu.com/people/` / `bilibili.com/space/`
- **借鉴**：写一个 `github_network_scraper.py` 变体，输入目标公司/实验室 seed 用户，输出候选人池。Token 成本低（5000 req/h 免费）。

#### 2. 会议论文挖掘（高优先，AI 岗位必做）
- OpenReview API（ICML/NeurIPS/ICLR）：走 `openreview-py` 官方 SDK，一次性拿全量论文
- CVF Open Access（CVPR/ICCV/WACV）：纯 HTML + PDF 二段式，PyMuPDF 只读首页抽邮箱
- 实测 ICML 2025 全量 11 分 29 秒，华人作者记录 8221 条
- **借鉴**：对 AI 研究岗，ICML/NeurIPS/ICLR/OpenReview + CVPR/ICCV 是必做渠道，比 LinkedIn 命中率更高。

#### 3. 华人候选人识别（高优先）
- 多维度加权评分：
  | 维度 | 权重 | 说明 |
  |---|---|---|
  | 姓氏匹配 | 0.4 | 中文姓氏库（Top 100+ 普通话 + 50+ 粤语 + 30+ 威妥玛） |
  | 机构匹配 | 0.35 | 中文高频机构库（C9/985/211/CAS/AI 实验室/企业研究院/港澳台/新加坡） |
  | 名字结构 | 0.15 | 拼音特征（first name ≤4 字符且全字母） |
  | ID 特征 | 0.1 | OpenReview ID 以 `~` 开头 |
  | 阈值 | ≥0.5 | 判定华人 |
- **借鉴**：移植到 `match-scorer` 或 `sourcing-scout`，阈值 0.5。

#### 4. 7 级去重指纹（中优先）
| 级别 | 标识符 | 优先级 |
|---|---|---|
| 1 | Email | 🔴 最高 |
| 2 | Google Scholar | 🟠 高 |
| 3 | LinkedIn | 🟡 中高 |
| 4 | GitHub | 🟡 中 |
| 5 | 个人网站 | 🟢 中低 |
| 6 | 组合指纹 | 🟢 低 |
| 7 | 来源 URL | ⚪ 最低 |
- **借鉴**：移植到候选池去重逻辑，尤其适合多渠道并发寻访。

#### 5. 领域话术库 + technical_hook（中优先）
- `{{technical_hook}}` 必须基于真实论文/主页内容生成，不能空泛
- `{{talk_track_paragraph}}` 从 talk-tracks.md 按领域预写，保证话术深度
- **借鉴**：`outreach-playbook` 可加「领域话术库」+「technical_hook 真实引用」两点；`{{technical_hook}}` 必须基于候选人真实论文/主页生成——这条原则可直接写入。

#### 6. 实验室主页抓取（三模式）
- 模式 1 卡片模式：`.people-person` / `.media.stream-item` Hugo Academic 卡片
- 模式 2 两阶段模式：列表页抽成员 URL → 逐个进详情页
- 模式 3 邮箱反向定位法：`soup.find_all(string=re.compile(r'@'))` 找邮箱节点，向上回溯 DOM 最多 4 层
- **借鉴**：邮箱反向定位法是通用兜底方案，未来抓非模板化学术主页时可复用。

#### 7. URL 5 级优先级
- P1 个人主页（`*.github.io`、`sites.google.com`、`~username`）
- P2 顶校（stanford/berkeley/cmu/mit/tsinghua/pku）
- P3 专业网络（scholar/dblp/semanticscholar，LinkedIn 需 BrightData）
- P4 GitHub/GitLab
- 排除域（YouTube/Medium/Reddit/Facebook 等）
- **借鉴**：可进 sourcing-scout 的「公开渠道」清单。

---

## 四、落地优先级建议（按 ROI 排序）

| 优先级 | 借鉴项 | 落到 Hunter 哪里 |
|---|---|---|
| P0 | [Confirmed]/[Signal]/[推断] 三级信号前缀 | `mapping-framework.md` 输出表格式 |
| P0 | poachabilityCategory 封闭枚举（中文 8-10 类） | `mapping-framework.md` Y 轴定义 |
| P0 | 15 列 mapping CSV schema + 薪资归一化 | `candidates/_lists/` 或新 `盘点/` 目录 |
| P0 | 报告骨架四段式 + 可信度分层 | 新 skill 或 `hunter-recommendation-report` 扩展 |
| P1 | 渠道分工表 + 猎聘不能按公司搜 | `search-strategist` references |
| P1 | 深挖三类假信号 + 完成判据 | `match-scorer` / `sourcing-scout` Eval |
| P1 | 期权水下信号 + 距上次融资时长 | `mapping-framework.md` Y 轴信号 |
| P2 | 可招性维度 + Tier 字段 + 画像/levelEquivalent | 候选池条目 schema |
| P2 | 「结论需足够样本」元规则 | `recruiting-orchestrator` 门禁 |
| P3 | GitHub 社交网络挖掘 + 会议论文挖掘 | 新 skill 或 `sourcing-scout` 模式 C |
| P3 | 华人识别评分表 + 7 级去重指纹 | `match-scorer` / 候选池去重 |
| P3 | 领域话术库 + technical_hook | `outreach-playbook` |

---

## 五、与现有 SOP 的冲突点

| 项目做法 | Hunter 现状 | 处理 |
|---|---|---|
| recruiting-copilot 用 Boss/猎聘 CLI | Hunter 用 hlc + Chrome 插件 | 渠道层不迁移，只迁移方法论与 schema |
| SourcingCompass 用 Crustdata API | Hunter 无 enrichment API | 可选接 IT桔子/企查查/同花顺，先标「待验证」 |
| Mapping-Skill 用 OpenReview/GitHub API | Hunter 只看猎聘 | 补 LinkedIn/脉脉/行业社区/GitHub，作为「暗池」寻访 |
| Mapping-Skill 走邮件+微信触达 | Hunter 走猎聘/BOSS IM + 电话 | 话术库可借鉴，触达渠道不变 |
| recruiting-copilot 产飞书/HTML | Hunter 产 docx | 保留 docx 为主，可选 HTML 扫读版 |
