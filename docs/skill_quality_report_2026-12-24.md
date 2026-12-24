# Skill 质量检查报告 — 2026-12-24

> 范围：`/Users/zachchou/proj/Hunter/skills/` 下 11 个 SKILL.md
> 工具链：官方 `skills-ref` 的 `agentskills validate` + `agent-ecosystem/skill-validator` v1.8.0 + 自写 `scripts/skill_lint.py`

## 安装

- `agentskills` 0.1.1（PyPI `skills-ref`，作者 Anthropic 的 Keith Lazuka）
  - venv：`~/.local/share/skills-ref-venv`；symlink：`~/.local/bin/agentskills`
- `skill-validator` v1.8.0（agent-ecosystem/skill-validator，darwin arm64 发布包，SHA256 校验通过）
  - `~/.local/bin/skill-validator`
- 自写：`scripts/skill_lint.py`、`scripts/search_gate_check.py`

## 命令

```bash
# 官方规范校验（每个 skill 目录）
cd /Users/zachchou/proj/Hunter/skills
for f in $(find . -name SKILL.md); do agentskills validate "$(dirname "$f")"; done

# 结构 + 链接 + 内容 + 语言污染四组检查
cd /Users/zachchou/proj/Hunter
skill-validator check skills -o json > /tmp/skill_validator_check.json

# Hunter 专项：frontmatter / 死链 / 用户级同步 / 跨文件模板缺口
python3 scripts/skill_lint.py
```

## 结果

| 工具 | 修复前 | 修复后 |
|:--|:--|:--|
| `agentskills validate` | 9/10 valid，job-card-builder 因 `version` 字段报不合规 | **11/11 valid** |
| `skill-validator check` | 0 error / 52 warning（exit 2） | **0 error / 47 warning** |
| `scripts/skill_lint.py` | 6 个 error | **0 error / 1 warning** |

### 修掉的问题

1. `job-card-builder/SKILL.md` 的 frontmatter 有官方不允许的 `version: 1.0.0` → 迁进 `metadata.version: "1.0.0"`；官方 validate 通过。
2. 5 个 description 大量引号列 trigger → 被 skill-validator 判 keyword-stuffing warning；改成自然句（语义不变）。
   - comm-note-structurer / interview-prep / job-card-builder / match-scorer / recruiting-orchestrator
3. （上一轮 lint 发现并已修）sourcing-scout 缺 frontmatter；candidate-profile / sourcing-scout / resume-diagnosis-scorer 不在 `~/.dsh/skills`；resume-diagnosis-scorer 一处死链；case-memory-template 缺「触达弹药」；candidate 文件名 HHMM→HHMMSS。
4. `scripts/skill_lint.py` 增加为本仓库的常驻专项 lint。

### 剩余 warning（不阻塞）

- `recruiting-orchestrator` 1 条：`references/examples/` 目录嵌套太深（可加 `--allow-nested-paths references/examples` 忽略）
- `resume-diagnosis-scorer` 12 条：`scripts/resume-scorer/` 深嵌套 / 测试与辅助脚本未在 SKILL.md 显式引用
- `skillpay-onboarding` 34 条：vendor 代码和 `config/` 目录导致的 unreferenced / deep nesting
- `scripts/skill_lint.py` 1 条：`@user_4c497759/jd-analyzer` 旧嵌套 skill 不可发现（未引用，建议归档）
- `skill-validator` 还提示 `references/闲鱼简历诊断评分体系v2规格.md` 约 20,454 tokens，建议拆分（未改，内容大）

### 未跑

- `skill-validator score evaluate`（LLM-as-judge）—— 需要 LLM 判官配置/凭证，本轮未跑。
