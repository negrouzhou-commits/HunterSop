---
name: resume-diagnosis-scorer
description: 闲鱼简历诊断商品的量化评分工具。当用户需要诊断/评分简历（.docx/.pdf）、生成简历诊断报告、判断简历与 JD 的匹配度、做面试官深挖预演，或提到"简历打分/简历诊断/ATS 体检/闲鱼简历商品"时使用。四轴评分体系（机器可读 28 + 结构完整 15 + 成果表达 30 + 岗位匹配 21 = 能力分 94，C3 职级对齐与 B8 技能分组不计分，口径 v3.0）。
license: MIT
compatibility: 需要 python3 及 scripts/resume-scorer/requirements.txt 依赖；LLM 语义判定需配置 LLM，未配置时直接报错不出报告。
allowed-tools: Read Write Edit Bash Glob Grep
metadata:
  version: "1.0.0"
---

# Resume Diagnosis Scorer（简历量化诊断）

## Overview

对简历做四轴量化诊断并输出闲鱼商品可直接交付的 Markdown 报告（底层仍是三层 25 项逐项判定，经 `axes.py` 聚合为四轴对外呈现）：

- **机器可读（28 分，A1-A7/A9/A10）**：纯脚本确定性判定，模拟 ATS 机器视角——「我投得进去吗」
- **结构完整（15 分，A8/B7/B9-B11）**：章节、摘要、信息密度、教育、时间线——「对方看得懂我是谁吗」
- **成果表达（30 分，B1/B3-B6）**：B1/B3/B4（及结构轴的 B7）走 LLM 语义判定；B2「动词开头」已于 v3.7.17 并入 B4（规则接行 + 逐行事实标注，分值由规则算）；LLM 未配置或调用失败时**直接报错、不出报告**——「看得出我做成了什么吗」
- **岗位匹配（21 分，C1/C2/C4/C5）**：需要提供 JD，是加价 SKU 的差异点；无 JD 时整轴未测、分母降为 73——「为什么是我不算别人」
- **C3 职级对齐（4 分）**：不计分标签，判定照常执行、单独呈现为「岗位硬约束」
- **B8 技能分组（2 分）**：v3.7.14 起不计分（只数技能区块行数，测不出技能质量），判定照常执行、呈现为「诊断提示」，只给改写建议
- **门槛封顶**：机器可读轴得分率 <60% 时，归一化总分强制 ≤60
- **D 面试官深挖（后置触达 SKU）**：`deepdive` 子命令，第二层追问预演 + 编造风险（fake_risk）检测

分档：≥85 优秀 ｜ 70–84 需整改 ｜ <70 建议重写（与规格 §五、`axes.py` 一致）。

## 工作流

### 1. 基础诊断（无 JD）

```bash
python3 <skill_dir>/scripts/resume-scorer/run.py diagnose <简历.docx|pdf> --out <报告.md>
```

### 2. 深度诊断（含 JD 匹配，加价 SKU）

```bash
python3 <skill_dir>/scripts/resume-scorer/run.py diagnose <简历> --jd <JD.txt> --out <报告.md>
```

用户给不了 JD 文件时：可让用户粘贴 JD 文本，先写入临时文件再传入 `--jd`。

### 3. 面试官深挖（后置触达交付物）

```bash
python3 <skill_dir>/scripts/resume-scorer/run.py deepdive <简历> --jd <JD.txt> --out <深挖报告.md>
```

### 4. LLM 判定模式

正式交付前必须配置。**v3.7.0 起 LLM 未配置或调用失败直接报错退出（退出码 3），不出报告**；B 层语义判定为「规则接行 + LLM 逐行标注」，模型按行号返回、不打分。配置写在 `~/.resume_llm.env`（600 权限，不入 git；`RESUME_LLM_ENV_FILE` 可改路径，环境变量同名亦可）。判定缓存默认在 `~/.cache/resume-scorer/llm`（`RESUME_LLM_CACHE_DIR` 可改）：

```bash
RESUME_LLM_BASE_URL=https://...        # Anthropic 或 OpenAI 兼容网关
RESUME_LLM_API_KEY=sk-...
RESUME_LLM_MODEL=claude-opus-5-5       # claude-* 自动走 /v1/messages，其余走 /v1/chat/completions
RESUME_LLM_FALLBACKS=glm-5.3-claude    # 主模型无可用上游时依次换用，逗号分隔
RESUME_LLM_PROTOCOL=anthropic          # 可选：auto（默认，按模型名猜）| anthropic | openai
RESUME_LLM_VOTES=3                     # 判定轮数；1 最快但分档边界会抖
```

值写不写引号都可以（`KEY="..."` 与 `KEY=...` 等价）。**兜底模型的名字不以 `claude-` 开头、但网关只给它开了 `/v1/messages` 时，必须显式设 `RESUME_LLM_PROTOCOL=anthropic`**：`auto` 会按名字猜成 chat/completions。实测 llmgateway 上的 `glm-5.3-claude` 就是这种情况；切换兜底模型时沿用这里配置的协议。

**三条硬约束**（换模型时最容易踩）：
1. 部分推理模型只接受 `temperature=1`（传 0 直接 400）→ 确定性靠「多轮取中位 + 边界从严 + 缓存」，不靠采样参数
2. 默认开启扩展思考的模型，思考 token 计入 `max_tokens`，额度给小了正文会返回空串或**中途截断** → 客户端固定传 `thinking:{"type":"disabled"}`，但 **llmgateway 不理会这个参数**（2026-11-16 实测：照样返回 thinking 块，截断时 `stop_reason` 仍报 `end_turn`）。所以客户端对 JSON 回复做完整性校验：不完整的不缓存，加倍 `max_tokens` 重试（上限 32000）；B 层分段初始额度 16000
3. 网关会抽风（503 / 504 / 连接拒绝）→ 先退避重试、再切兜底模型；仍失败则直接报错退出（退出码 3），不出报告。判定轮次全部异常时降级 `llm_partial`，报告标「LLM 部分判定，需人工复核」

`--offline` 只做链路调试，B 层用离线启发式，报告标「链路调试模式」，**不得交付**。

### 5. 维护校验

在 `scripts/resume-scorer/` 下：`python3 check_all.py`（全量，含下列全部）、`python3 check_contract.py`（分值契约）、`python3 check_spec_doc.py`（规格↔代码）、`python3 check_regression.py`（12 份语料回归：默认重放对比快照（LLM 缓存，秒级）；`--record` 重录；`--against <git-ref>` 新旧对比；`--offline` 离线。硬门槛 = 分档/封顶/判定模式/岗位匹配已测/单项漂移 > 满分 40%，容差 = 总分 ±2。语料根 `RESUME_CORPUS_DIR`（默认 `~/persona/jobhunter/素材/简历数据集/`），可用 0 份时直接退出码 2 拒绝空转）、`python3 check_workbench.py`（改写工作台验收：回执解析/映射/渲染/数字闸门/CLI 退出码，不调 LLM）。改分数或解析后必须跑并处理 FAIL，改呈现层跑它确认零漂移。后者需要一份简历样本，从 `RESUME_CORPUS_DIR`（默认 `~/persona/jobhunter/素材/简历数据集/`，递归查找）读取 pdf/docx。简历含真实个人信息，语料目录不得放进本仓库。

## 交付规范（闲鱼商品口径）

1. **报告呈现遵循 E 原则**：首页只出现总分一次 + 分层得分表，正文是问题清单而非说教；每项给「现状 → 为什么扣分 → 怎么改」
2. **加价引导**：无 JD 跑完基础诊断后，在回复中主动提示「提交 JD 可解锁岗位匹配 21 分 + 深挖报告」——这是 D-20261109-04 终审确定的后置触达路径，不要在首单强行推销
3. **免责声明**：报告末尾保留工具生成的免责声明，不得删除
4. **红线**：离线（无 LLM）或 LLM 调用失败时生成的报告只可用于链路调试，不可交付给买家；交付前检查报告头部是否是「LLM 判定 + 人工复核」
5. **人工复核**：成果表达轴 LLM 判定分数与脚本预估漂移超过 ±3 分时，以人工阅读简历后的判断为准并注明

## 参考

- 逐项判定标准：`references/闲鱼简历诊断评分体系v2规格.md`（四轴 94 分完整规格 v3.0，随技能一起分发）
- 使用 SOP 与架构说明：`scripts/resume-scorer/README.md`
- 示例输出：原计划放在 scripts/resume-scorer/ 下的「示例输出」目录（测试报告_v3四轴/深度测试/深挖测试/示例 JD）—— ⚠️ 该目录当前未随仓库提交（2026-12-24 lint 发现）
