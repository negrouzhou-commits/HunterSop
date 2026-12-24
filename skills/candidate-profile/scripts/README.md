# scripts — 可选批量脚本

> 单份简历直接让 Claude 用 Read/WebFetch 读即可，**不需要跑脚本**。
> `batch_api.py` 用于「批量处理一个文件夹 + 需要严格 schema 校验」时，需自备 Anthropic API 凭据。

## 安装

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

依赖：`anthropic`、`pydantic`、`pypdf`。DOCX 用 macOS 自带 `textutil`，无需额外包。

## 凭据

```bash
export ANTHROPIC_API_KEY=sk-ant-...
# 或 DeepSeek 等兼容中转：
export ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
export ANTHROPIC_AUTH_TOKEN=sk-...
```

模型默认 `claude-opus-5-5`，可用 `CANDIDATE_PROFILE_MODEL` 或 `--model` 覆盖。

## 用法

```bash
# 处理单份文件
.venv/bin/python batch_api.py 简历.pdf

# 处理整个目录（递归），输出到 candidates/
.venv/bin/python batch_api.py ~/proj/Hunter/侯选人简历 --out ~/proj/Hunter/candidates

# 指定模型
.venv/bin/python batch_api.py 简历.docx --model claude-haiku-5-5
```

支持输入：`.pdf` `.docx` `.md` `.txt`；输出文件名 `日期-姓名-公司.md`。
