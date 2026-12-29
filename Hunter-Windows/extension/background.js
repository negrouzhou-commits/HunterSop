// Hunter Capture — 纯浏览器版：点图标 → 抓取 → 结构化（或生成指令），无需本地服务。

const PROVIDERS = {
  deepseek: { label: "DeepSeek", base_url: "https://api.deepseek.com", model: "deepseek-chat" },
  doubao: { label: "豆包（火山方舟）", base_url: "https://ark.cn-beijing.volces.com/api/v3", model: "doubao-pro-32k" },
  qianwen: { label: "千问（阿里百炼）", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  custom: { label: "自定义（OpenAI 兼容）", base_url: "", model: "" },
};

const SYSTEM_PROMPT = `你是一名资深猎头助理。用户会给你一段从网页抓取的 Markdown 正文，来源可能是候选人的 LinkedIn 主页、简历、职位描述或公司页面。

请把内容整理成结构化档案。规则：
1. 只提取原文中真实出现的信息，严禁编造或猜测；缺失的字段留空（空字符串或空数组），不要用「未知」占位。
2. 判断 page_type：candidate（个人信息/简历/LinkedIn 主页）、job（职位描述/招聘）、company（公司主页）、other（其他）。
3. name 保留原文写法（英文名或中文名），不要音译、不要加敬称。
4. current_title / current_company：候选人当前的职位与公司。优先取页面最顶部标题正下方的职位和公司，其次是时间上最新的一段工作经历（如「至今」的那段）。
5. 个人概况（通常出现在简历顶部的概况栏，务必逐项提取）：location 现居地/常驻城市（区别于 job_intention 的期望城市）、gender 性别、age 年龄、degree 最高学历、work_years 工作年限、current_salary 当前薪资、job_status 求职状态。注意概况栏常是连写无空格的，如「男33岁马尔代夫本科工作11年60k·24薪」要拆解出 gender=男、age=33岁、location=马尔代夫、degree=本科、work_years=11年、current_salary=60k·24薪，一项都不能漏。
6. summary：用一两句话概括这个人的核心情况，只陈述原文事实（这是你生成的摘要，区别于 self_evaluation）。
7. self_evaluation：简历里的「自我评价/个人简介/关于我」部分，尽量保留候选人原文，不要大幅改写或缩写。
8. job_intention：求职意向，含 desired_title（期望职位）/desired_city（期望城市）/salary（期望薪资）/availability（到岗时间）。
9. experience：按时间倒序（如原文可判断），每条含 company/title/department（所在部门）/start_date/end_date/team_size（下属人数或团队规模）/salary（薪资，如原文出现）/highlights（职责与业绩，用简洁要点转述，不要过度扩写）。
10. projects：项目经历（技术岗常见），每条含 name（项目名）/role（担任角色）/description（一句话说明）/highlights（要点）。
11. education：每条含 school（学校）/degree（学位）/major（专业）/years（年份）/school_tag（学校标签：统招、211、985、双一流、一本等）。
12. contact：对象，含 email/phone/wechat/other 四个字段，只填原文真实出现的联系方式。
13. skills 填技能列表；languages 填语言能力（如「英语 CET-6」「日语 N1」）；certifications 填证书（如 PMP、注册会计师）；tags 填行业、职能方向、职级等检索关键词（如 AI、算法、P8），控制在 10 个以内。
14. 非 candidate 页面：把职位/公司的关键信息填入相应字段（如 job 的 title/company），并在 summary 中概括。`;

const JSON_OUTPUT_INSTRUCTION = `

输出要求：只输出一个 JSON 对象，不要用 markdown 代码块包裹，不要输出任何解释或额外文字。
字段结构如下（缺失字段用空字符串或空数组，严禁编造）：
{
  "page_type": "candidate",
  "name": "", "current_title": "", "current_company": "", "location": "",
  "gender": "", "age": "", "degree": "", "work_years": "", "current_salary": "", "job_status": "",
  "summary": "", "self_evaluation": "",
  "job_intention": {"desired_title": "", "desired_city": "", "salary": "", "availability": ""},
  "experience": [{"company": "", "title": "", "department": "", "start_date": "", "end_date": "", "team_size": "", "salary": "", "highlights": []}],
  "projects": [{"name": "", "role": "", "description": "", "highlights": []}],
  "education": [{"school": "", "degree": "", "major": "", "years": "", "school_tag": ""}],
  "skills": [], "languages": [], "certifications": [], "tags": [],
  "contact": {"email": "", "phone": "", "wechat": "", "other": ""}
}`;

const NOISE_KEYWORDS = ["金领券", "开抢", "已售出", "现在开始聊聊吧", "TA当前在线", "回复快", "查看大图", "举报该简历", "下载简历", "手机查看"];
const NOISE_EXACT = new Set(["在线", "未读", "全部", "_2_", "2", "查看大图", "已读"]);

// ---------- 搜索结果列表页（粗筛清单） ----------

const LIST_SYSTEM_PROMPT = `你是一名资深猎头助理。用户给你一段从招聘网站「人才搜索结果列表页」抓取的 Markdown，里面是一批候选人卡片（猎聘 / BOSS 直聘等人才搜索结果）。

请把每个候选人卡片提取成一条记录。规则：
1. 只提取原文真实出现的信息，严禁编造或猜测；缺失字段留空。
2. 页面上的筛选器、排序、分页、广告、运营位、功能按钮、平台提示都不是候选人，全部忽略。
3. 每条记录的字段：name 姓名（保留原文写法，如「李先生」「张女士」）；title 当前职位；company 当前公司；location 城市；work_years 工作年限；degree 学历；salary 薪资（当前或期望，按原文标注）；status 求职状态或活跃度（如有）；keywords 该卡片上出现的技术/行业关键词（最多 6 个）；note 一句话概括该候选人的亮点或明显缺口（只基于原文，没有可写的就留空）。
4. 同一人只保留一条；无法确认是候选人卡片的内容直接跳过。
5. 按列表页原有顺序输出，不要排序、不要筛选、不要评价推荐。`;

const LIST_JSON_INSTRUCTION = `

输出要求：只输出一个 JSON 对象，不要用 markdown 代码块包裹，不要输出任何解释或额外文字。
结构为 {"items": [...]}，每项字段如下（缺失字段用空字符串或空数组，严禁编造）：
{"items": [{"name": "", "title": "", "company": "", "location": "", "work_years": "", "degree": "", "salary": "", "status": "", "keywords": [], "note": ""}]}`;

// ---------- 本地服务（可选，优先直存候选库） ----------

const LOCAL_SERVER = "http://127.0.0.1:8765";

async function serverHealth() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 1500);
  try {
    const r = await fetch(LOCAL_SERVER + "/health", { signal: ctrl.signal });
    if (!r.ok) return null;
    return await r.json();
  } catch (e) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

async function postCapture(payload) {
  const r = await fetch(LOCAL_SERVER + "/capture", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || !data.ok) throw new Error(data.error || "HTTP " + r.status);
  return data;
}

function cleanMarkdown(md) {
  const lines = md.split("\n");
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const s = lines[i].trim();
    if (s === "我的沟通" && i > 15) break;
    if (/^\[[^\]]+\]\(#[^)]*\)$/.test(s)) continue;
    if (NOISE_KEYWORDS.some((k) => s.includes(k))) continue;
    if (NOISE_EXACT.has(s)) continue;
    if (/^[A-Za-z0-9_\-]{30,}$/.test(s)) continue;
    out.push(lines[i]);
  }
  return out.join("\n").trim();
}

async function getConfig() {
  const s = await chrome.storage.local.get("llmConfig");
  return Object.assign({ provider: "deepseek", baseUrl: "", model: "", apiKey: "" }, s.llmConfig || {});
}

function resolveSettings(cfg) {
  const preset = PROVIDERS[cfg.provider] || {};
  return {
    baseUrl: (cfg.baseUrl || preset.base_url || "").trim(),
    model: (cfg.model || preset.model || "").trim(),
    apiKey: (cfg.apiKey || "").trim(),
  };
}

async function chatCompletion(messages) {
  const cfg = await getConfig();
  const s = resolveSettings(cfg);
  const url = s.baseUrl.replace(/\/+$/, "") + "/chat/completions";
  const body = {
    model: s.model,
    messages,
    max_tokens: 16000,
    temperature: 0,
    response_format: { type: "json_object" },
  };
  let res;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + s.apiKey },
      body: JSON.stringify(body),
    });
  } catch (e) {
    throw new Error("无法连接 LLM 服务，请检查网络或 Base URL");
  }
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.text()).slice(0, 300); } catch (e) {}
    if (res.status === 401) throw new Error("API Key 无效（401），请在「选项」里重新配置");
    if (res.status === 429) throw new Error("请求被限流（429），请稍后重试");
    throw new Error("LLM API 错误 " + res.status + "：" + detail);
  }
  const data = await res.json();
  const text = (data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content) || "";
  return String(text).trim();
}

function parseJsonLenient(text) {
  let t = String(text).trim();
  t = t.replace(/^```[a-zA-Z]*\s*\n?/, "").replace(/\n?```\s*$/, "");
  try { return JSON.parse(t); }
  catch (e) {
    const m = t.match(/\{[\s\S]*\}/);
    if (m) return JSON.parse(m[0]);
    throw e;
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function structure(markdown) {
  const messages = [
    { role: "system", content: SYSTEM_PROMPT + JSON_OUTPUT_INSTRUCTION },
    { role: "user", content: markdown },
  ];
  let lastErr;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const text = await chatCompletion(messages);
      if (!text) { lastErr = new Error("模型未返回内容"); await sleep(1500); continue; }
      return parseJsonLenient(text);
    } catch (e) {
      lastErr = e;
      await sleep(1500);
    }
  }
  throw new Error("结构化失败（已重试 3 次）: " + (lastErr && lastErr.message));
}

async function structureList(markdown) {
  const messages = [
    { role: "system", content: LIST_SYSTEM_PROMPT + LIST_JSON_INSTRUCTION },
    { role: "user", content: markdown },
  ];
  let lastErr;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const text = await chatCompletion(messages);
      if (!text) { lastErr = new Error("模型未返回内容"); await sleep(1500); continue; }
      const obj = parseJsonLenient(text);
      return Array.isArray(obj && obj.items) ? obj.items : [];
    } catch (e) {
      lastErr = e;
      await sleep(1500);
    }
  }
  throw new Error("列表解析失败（已重试 3 次）: " + (lastErr && lastErr.message));
}

function renderMarkdown(p, url, capturedAt) {
  const label = { candidate: "候选人", job: "职位", company: "公司", other: "其他" }[p.page_type] || p.page_type || "其他";
  const lines = ["---", "类型: " + label];
  if (p.name) lines.push("姓名: " + p.name);
  if (p.current_title) lines.push("当前职位: " + p.current_title);
  if (p.current_company) lines.push("当前公司: " + p.current_company);
  if (p.location) lines.push("地点: " + p.location);
  if (p.gender) lines.push("性别: " + p.gender);
  if (p.age) lines.push("年龄: " + p.age);
  if (p.degree) lines.push("学历: " + p.degree);
  if (p.work_years) lines.push("工作年限: " + p.work_years);
  if (p.current_salary) lines.push("当前薪资: " + p.current_salary);
  if (p.job_status) lines.push("求职状态: " + p.job_status);
  lines.push("来源: " + (url || ""));
  lines.push("抓取时间: " + (capturedAt || ""));
  if (p.tags && p.tags.length) lines.push("标签: " + p.tags.join(", "));
  lines.push("---", "");

  if (p.name && p.current_title) lines.push("# " + p.name + " — " + p.current_title);
  else if (p.name) lines.push("# " + p.name);
  else lines.push("# " + label + "档案");
  if (p.current_company) {
    lines.push("");
    lines.push("> 当前公司：" + p.current_company + (p.location ? "　|　" + p.location : ""));
  }
  lines.push("");

  if (p.summary) lines.push("## 摘要", "", p.summary, "");
  if (p.job_intention) {
    const ji = p.job_intention;
    const parts = [
      ["期望职位", ji.desired_title], ["期望城市", ji.desired_city],
      ["期望薪资", ji.salary], ["到岗时间", ji.availability],
    ].filter((x) => x[1]).map((x) => x[0] + "：" + x[1]);
    if (parts.length) {
      lines.push("## 求职意向", "");
      parts.forEach((x) => lines.push("- " + x));
      lines.push("");
    }
  }
  if (p.self_evaluation) lines.push("## 自我评价", "", p.self_evaluation, "");
  if (p.experience && p.experience.length) {
    lines.push("## 工作经历", "");
    p.experience.forEach((e) => {
      const dates = [e.start_date, e.end_date].filter(Boolean).join(" — ");
      let head = [e.title, e.company].filter(Boolean).join(" / ") || "未标注";
      if (dates) head += " (" + dates + ")";
      lines.push("### " + head);
      const meta = [
        e.department ? "部门：" + e.department : "",
        e.team_size ? "下属：" + e.team_size : "",
        e.salary ? "薪资：" + e.salary : "",
      ].filter(Boolean);
      if (meta.length) lines.push("> " + meta.join("　|　"));
      (e.highlights || []).forEach((h) => lines.push("- " + h));
      lines.push("");
    });
  }
  if (p.projects && p.projects.length) {
    lines.push("## 项目经历", "");
    p.projects.forEach((pr) => {
      let head = pr.name || "未命名项目";
      if (pr.role) head += "（" + pr.role + "）";
      lines.push("### " + head);
      if (pr.description) lines.push(pr.description);
      (pr.highlights || []).forEach((h) => lines.push("- " + h));
      lines.push("");
    });
  }
  if (p.education && p.education.length) {
    lines.push("## 教育背景", "");
    p.education.forEach((ed) => {
      let base = [ed.school, ed.degree, ed.major, ed.years].filter(Boolean).join("　");
      if (ed.school_tag) base += "（" + ed.school_tag + "）";
      lines.push("- " + base);
    });
    lines.push("");
  }
  if (p.skills && p.skills.length) lines.push("## 技能", "", p.skills.join(", "), "");
  const c = p.contact || {};
  if (c.email || c.phone || c.wechat || c.other) {
    lines.push("## 联系方式", "");
    [["邮箱", c.email], ["电话", c.phone], ["微信", c.wechat], ["其他", c.other]].forEach((x) => {
      if (x[1]) lines.push("- " + x[0] + "：" + x[1]);
    });
    lines.push("");
  }
  if ((p.languages && p.languages.length) || (p.certifications && p.certifications.length)) {
    lines.push("## 语言与证书", "");
    if (p.languages && p.languages.length) lines.push("- 语言：" + p.languages.join(", "));
    if (p.certifications && p.certifications.length) lines.push("- 证书：" + p.certifications.join(", "));
    lines.push("");
  }
  return lines.join("\n").trim() + "\n";
}

function buildPromptPackage(cleaned) {
  const chatInstruction = `请把「--- 原文 ---」之后的内容，整理成一份候选人结构化档案，用 Markdown 输出，格式如下：

# 姓名 — 当前职位
## 摘要
## 求职意向（如有）
## 自我评价（如有）
## 工作经历（公司/职位/起止时间 + 业绩要点，按时间倒序）
## 项目经历（如有）
## 教育背景
## 技能
## 语言与证书（如有）
## 联系方式（如有）

规则：只提取原文真实信息，缺失留空，绝不编造；姓名保留原文写法。`;
  return "# 待结构化：候选人原文\n\n" +
    "请把下面内容粘贴到豆包 / 千问 / WorkBuddy 等任意 AI 对话里，即可得到结构化档案。\n\n" +
    chatInstruction + "\n\n--- 原文 ---\n\n" + cleaned;
}

function buildFilename(p) {
  const ts = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const stamp = `${ts.getFullYear()}-${pad(ts.getMonth() + 1)}-${pad(ts.getDate())}_${pad(ts.getHours())}${pad(ts.getMinutes())}${pad(ts.getSeconds())}`;
  const safe = (s) => String(s || "").replace(/[\\/:*?"<>|\r\n\t]+/g, "-").replace(/\s+/g, " ").trim().slice(0, 60) || "未命名";
  let base;
  if (p.name) {
    base = `${stamp}-${safe(p.name)}`;
    if (p.current_company) base += `-${safe(p.current_company)}`;
  } else {
    base = `${stamp}-${p.page_type || "other"}`;
  }
  return base + ".md";
}

function cell(s) {
  return String(s || "").replace(/\n/g, " ").replace(/\|/g, "｜").trim();
}

function renderListMarkdown(items, url, capturedAt) {
  const lines = [
    "---",
    "类型: 搜索列表粗筛",
    "来源: " + (url || ""),
    "抓取时间: " + (capturedAt || ""),
    "人数: " + items.length,
    "---",
    "",
    "# 搜索结果粗筛清单",
    "",
    "| # | 姓名 | 现职位 | 公司 | 城市 | 年限 | 学历 | 薪资 | 关键词 | 备注 |",
    "|--:|:--|:--|:--|:--|:--|:--|:--|:--|:--|",
  ];
  items.forEach((it, i) => {
    lines.push("| " + [
      i + 1, it.name || "?", it.title, it.company, it.location,
      it.work_years, it.degree, it.salary,
      (it.keywords || []).join("、").slice(0, 80), it.note,
    ].map(cell).join(" | ") + " |");
  });
  lines.push("");
  lines.push("> 用法：把本文件发给 Claude（如「按 XX 案件粗筛这份清单，挑出值得细抓的」），或人工挑 3–5 人回平台打开详情页细抓。");
  lines.push("");
  return lines.join("\n").trim() + "\n";
}

function buildListFilename(data) {
  const ts = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const stamp = `${ts.getFullYear()}-${pad(ts.getMonth() + 1)}-${pad(ts.getDate())}_${pad(ts.getHours())}${pad(ts.getMinutes())}${pad(ts.getSeconds())}`;
  const safe = (s) => String(s || "").replace(/[\\/:*?"<>|\r\n\t]+/g, "-").replace(/\s+/g, " ").trim().slice(0, 40);
  return `${stamp}-列表粗筛${safe(data && data.title) ? "-" + safe(data.title) : ""}.md`;
}

function buildListPromptPackage(cleaned) {
  const instruction = `请把「--- 原文 ---」之后的内容整理成一张「搜索结果粗筛清单」Markdown 表格，列：# / 姓名 / 现职位 / 公司 / 城市 / 年限 / 学历 / 薪资 / 关键词 / 备注。
规则：只提取原文真实出现的信息，严禁编造；筛选器、分页、广告、运营位不是候选人，全部忽略；同一人只留一条；按原顺序输出。`;
  return "# 待粗筛：搜索列表原文\n\n" +
    "请把下面内容粘贴到豆包 / 千问 / WorkBuddy 等任意 AI 对话里，即可得到粗筛清单。\n\n" +
    instruction + "\n\n--- 原文 ---\n\n" + cleaned;
}

async function extract(tabId) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ["lib/turndown.js"] });
  const results = await chrome.scripting.executeScript({ target: { tabId }, func: extractPage });
  const r = results && results[0] && results[0].result;
  if (!r) throw new Error("无法从页面提取内容");
  return r;
}

function extractPage() {
  const body = document.body;
  if (!body) return null;
  const clone = body.cloneNode(true);
  const remove = [
    "script", "style", "noscript", "iframe", "svg", "canvas", "form",
    "button", "input", "select", "textarea", "video", "audio", "template",
    "nav", "header", "footer", "aside", "img", "picture",
    "[aria-hidden='true']", "[role='navigation']", "[role='banner']",
    "[class*='advertisement']", "[class*='cookie']", "[class*='modal']",
    "[id*='cookie']", "[id*='ads']", "[class*='ads']",
  ];
  clone.querySelectorAll(remove.join(",")).forEach((el) => el.remove());
  let md;
  try {
    const td = new window.TurndownService({ headingStyle: "atx", codeBlockStyle: "fenced", bulletListMarker: "-" });
    md = td.turndown(clone.innerHTML);
  } catch (e) {
    md = clone.innerText || "";
  }
  md = md.replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  return { url: document.location.href, title: document.title, markdown: md };
}

chrome.action.onClicked.addListener(async (tab) => {
  if (!tab || !tab.id) return;
  try {
    await setBadge("…", "#888888");
    const data = await extract(tab.id);
    const cleaned = cleanMarkdown(data.markdown || "");
    if (!cleaned) throw new Error("页面内容为空，可能未加载完成或不可抓取");

    const capturedAt = new Date().toLocaleString("zh-CN", { hour12: false });

    // 本地服务在跑且已配 Key → 直接落盘候选库，无需下载搬运
    const health = await serverHealth();
    if (health && health.has_key) {
      try {
        const saved = await postCapture({ markdown: data.markdown, url: data.url, title: data.title });
        await setBadge("✓", "#1a7f37");
        notify("已存入候选库", saved.filename || "");
        return;
      } catch (e) {
        console.warn("[Hunter] 本地服务抓取失败，转浏览器模式：", e);
      }
    }

    const cfg = await getConfig();
    const s = resolveSettings(cfg);

    let result;
    if (s.apiKey && s.baseUrl) {
      const profile = await structure(cleaned);
      const content = renderMarkdown(profile, data.url, capturedAt);
      result = {
        mode: "structured",
        title: profile.name ? profile.name + (profile.current_company ? " - " + profile.current_company : "") : (profile.page_type || "档案"),
        filename: buildFilename(profile),
        content,
      };
      await setBadge("✓", "#1a7f37");
      notify("已结构化", result.title);
    } else {
      const content = buildPromptPackage(cleaned);
      result = { mode: "raw", title: "待结构化", content, filename: null };
      await setBadge("raw", "#9a6700");
      notify("已生成结构化指令", "复制后粘贴到你的豆包 / 千问 / WorkBuddy 即可");
    }

    await chrome.storage.local.set({ lastResult: result });
    await chrome.tabs.create({ url: chrome.runtime.getURL("result.html") });
  } catch (e) {
    await setBadge("✗", "#cf222e");
    const msg = (e && e.message) ? e.message : String(e);
    notify("抓取失败", msg);
    console.error("[Hunter]", e);
  }
});

// ---------- 列表粗筛：右键插件图标 / 网页右键 / 快捷键 ----------

async function captureList(tabId) {
  try {
    await setBadge("…", "#888888");
    const data = await extract(tabId);
    const cleaned = cleanMarkdown(data.markdown || "");
    if (!cleaned) throw new Error("页面内容为空，可能未加载完成或不可抓取");

    const capturedAt = new Date().toLocaleString("zh-CN", { hour12: false });

    // 1) 本地服务在跑且已配 Key → 直接落盘 candidates/_lists/
    const health = await serverHealth();
    if (health && health.has_key) {
      try {
        const saved = await postCapture({ markdown: data.markdown, url: data.url, title: data.title, mode: "list" });
        await setBadge("✓", "#1a7f37");
        notify("粗筛清单已存候选库", (saved.count != null ? saved.count + " 人 · " : "") + (saved.filename || ""));
        return;
      } catch (e) {
        console.warn("[Hunter] 本地服务列表抓取失败，转浏览器模式：", e);
      }
    }

    // 2) 浏览器直连 LLM → 结果页展示 + 下载
    const cfg = await getConfig();
    const s = resolveSettings(cfg);
    if (s.apiKey && s.baseUrl) {
      const items = await structureList(cleaned);
      const content = renderListMarkdown(items, data.url, capturedAt);
      const result = {
        mode: "list",
        title: "粗筛清单（" + items.length + " 人）",
        filename: buildListFilename(data),
        content,
      };
      await chrome.storage.local.set({ lastResult: result });
      await chrome.tabs.create({ url: chrome.runtime.getURL("result.html") });
      await setBadge("✓", "#1a7f37");
      notify("列表已粗筛", result.title);
      return;
    }

    // 3) 都没有 → 生成待粗筛提示包
    const content = buildListPromptPackage(cleaned);
    const result = { mode: "raw", title: "待粗筛", content, filename: null };
    await chrome.storage.local.set({ lastResult: result });
    await chrome.tabs.create({ url: chrome.runtime.getURL("result.html") });
    await setBadge("raw", "#9a6700");
    notify("已生成粗筛指令", "复制后粘贴到你的豆包 / 千问 / WorkBuddy 即可");
  } catch (e) {
    await setBadge("✗", "#cf222e");
    const msg = (e && e.message) ? e.message : String(e);
    notify("列表抓取失败", msg);
    console.error("[Hunter]", e);
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "hunter-capture-list",
    title: "抓取本页为搜索列表粗筛（搜索结果页用）",
    contexts: ["action", "page"],
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === "hunter-capture-list" && tab && tab.id) captureList(tab.id);
});

chrome.commands.onCommand.addListener((command) => {
  if (command !== "capture-list") return;
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (tabs && tabs[0] && tabs[0].id) captureList(tabs[0].id);
  });
});

function setBadge(text, color) {
  return new Promise((resolve) => {
    chrome.action.setBadgeBackgroundColor({ color }, () => chrome.action.setBadgeText({ text }, resolve));
  });
}

function notify(title, message) {
  try {
    chrome.notifications.create({ type: "basic", iconUrl: "icons/icon128.png", title, message });
  } catch (e) {
    console.log(`[Hunter] ${title}: ${message}`);
  }
}
