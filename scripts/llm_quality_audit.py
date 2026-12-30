#!/usr/bin/env python3
"""LLM 质检 runner：调 ENV 里的 MOONSHOT_API_KEY（Kimi 系）跑全链路质量审计。

背景（2026-12-29）：一天三起契约事故（gen 带引号×read 不剥引号、wrapper 自递归、
回执作废件阻塞门禁）。用户要求「拉子 agent 用其它模型跑 lint 全盘质检」——
用环境里配好的 LLM Key（Moonshot/Kimi），不走 Claude 子 agent。

四路审计（模型按复杂度分配）：
  A 契约审计   kimi-k3.1-pro          skill 文档 ↔ 脚本/CLI 的数据格式、参数、路径契约
  B 脚本深检   kimi-k3.1-pro-highspeed  scripts/*.py *.sh 代码级 lint（shell 陷阱/竞态/错误处理）
  C CLI 漂移   kimi-k3.1-pro-highspeed  hunter-cli 质检 + 文档 hlc 用法 vs cli.py 真实参数
  D 机械盘点   kimi-k3.2-flash         存在性检查（SKILL.md 引用是否落盘）+ 闸门覆盖度清单

输出：docs/audit/report_A/B/C/D.md + 汇总 docs/audit/skill-chain-audit-<date>.md
只读本地文件、只调 Moonshot API，不碰 hlc 平台命令（当前风控熔断期）。

用法：python3 scripts/llm_quality_audit.py [--only A,B,C,D] [--concurrency 2]
"""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "docs/audit"
BASE = "https://api.moonshot.cn/v1/chat/completions"

# 每路审计的：模型 / 系统提示 / 允许读的材料 glob / 输出文件
TASKS = {
    "A": {
        "model": "kimi-k2.6",
        "title": "契约审计：skill 文档 ↔ 脚本/CLI",
        "system": (
            "你是资深软件审计员，输出以报告正文为优先、推理保持简短。任务：找出「文档承诺」与「代码现实」之间的断裂。"
            "重点：① skill 文档里描述的数据流（产出到哪、消费从哪、字段名/格式/分隔符），"
            "脚本代码是否真按这个格式读写；② 文档里的命令行用法（hlc/脚本参数）与 CLI 实际参数是否一致；"
            "③ 文档引用的文件路径是否与脚本实际写入路径一致。"
            "已知病例（2026-12-29 广州健康产投案）：scripts/hlc_resume_ids.py gen 曾输出带引号行"
            "「\\\"rid|seq|desc\\\"」，而旧 scripts/resume_batch_parallel.sh（已删）用 IFS='|' read -r 读，"
            "引号拼进 URL 报「简历编号异常」。同类「A 产 B 消格式不对齐」是头号猎物。"
            "输出格式：按严重度排序的清单，每条含 [严重度 P1/P2/P3] [证据 file:line 双方引用] [触发场景] [修复建议]。"
            "不确定的标【待人工核】，不许编造行号。最后给一句总体评价。用中文。"
        ),
        "materials": ["skills/recruiting-orchestrator/SKILL.md",
                      "skills/search-strategist/SKILL.md",
                      "skills/candidate-profile/SKILL.md",
                      "skills/match-scorer/SKILL.md",
                      "scripts/hlc_resume_ids.py",
                      "scripts/resume_batch_parallel.py",
                      "scripts/convert_raw_to_txt.py",
                      "scripts/profile_runner_parallel.py",
                      "scripts/build_match_manifest.py",
                      "scripts/pd151_assemble_pool.py",
                      "scripts/search_gate_check.py",
                      "scripts/check_resume_ids_contract.py",
                      "hunter-cli/hlc/cli.py"],
        "out": "report_A.md",
    },
    "B": {
        "model": "kimi-k2.7-code",
        "title": "脚本深检：scripts 代码级 lint",
        "system": (
            "你是 shell/python 代码审查专家，输出以报告正文为优先、推理保持简短（正文写完即停）。任务：对 scripts/ 下通用脚本（跳过 细抓_* 历史一次性脚本）做代码级质检。"
            "重点：① shell 引用陷阱（未加引号的变量扩展、word splitting、read 不剥引号）；"
            "② 并发竞态（多 worker 写同一文件、锁缺失、信号处理）；③ 错误处理缺口（set -e 缺失、"
            "管道中间失败被吞、curl/API 超时未设）；④ 硬编码路径/密钥；⑤ 死代码与 TODO 债。"
            "已知病例：verify.sh 曾用 macOS 不存在的 timeout 命令；hlc wrapper 曾被覆盖成自递归。"
            "输出：按文件分组的问题清单，每条 [P1/P2/P3] file:line + 问题 + 修复建议。"
            "P1=会出错/已出错，P2=脆弱，P3=风格。用中文。"
        ),
        "materials": ["scripts/resume_batch_parallel.py",
                      "scripts/verify.sh", "scripts/skill_lint.py", "scripts/search_gate_check.py",
                      "scripts/hlc_resume_ids.py", "scripts/check_resume_ids_contract.py",
                      "scripts/convert_raw_to_txt.py", "scripts/profile_runner_parallel.py",
                      "scripts/build_match_manifest.py", "scripts/pd151_assemble_pool.py",
                      "scripts/pd151_split_batches.py", "scripts/pd151_postprocess.py",
                      "scripts/liepin_pace.py", "scripts/make_icons.py"],
        "out": "report_B.md",
    },
    "C": {
        "model": "kimi-k2.7-code",
        "title": "CLI 漂移：hunter-cli 质检 + 文档对齐",
        "system": (
            "你是 Python CLI 审计员，输出以报告正文为优先、推理保持简短。两部分："
            "① hunter-cli/hlc/*.py 代码质检：daemon/socket 资源泄漏、异常吞没、超时缺失、"
            "全局状态竞态（pace/count 文件的并发写）；tests/ 覆盖了什么漏了什么。"
            "② 漂移检查：CLAUDE.md 与 skills/recruiting-orchestrator/SKILL.md 里写的 hlc 用法"
            "（参数名、行为描述如「--company 多公司一次搜」「resume_pace 30-90s」）"
            "与 cli.py/search.py/resume.py 实际参数、实际实现是否一致，列出漂移点。"
            "输出：两部分分开列，每条 [P1/P2/P3] file:line + 证据 + 修复建议。用中文。"
        ),
        "materials": ["hunter-cli/hlc/cli.py", "hunter-cli/hlc/search.py", "hunter-cli/hlc/resume.py",
                      "hunter-cli/hlc/daemon.py", "hunter-cli/hlc/browser.py", "hunter-cli/hlc/activity.py",
                      "hunter-cli/hlc/risk.py", "hunter-cli/hlc/greet.py",
                      "CLAUDE.md", "skills/recruiting-orchestrator/SKILL.md",
                      "hunter-cli/README.md", "hunter-cli/tests/"],
        "out": "report_C.md",
    },
    "D": {
        "model": "kimi-k2.6",
        "title": "机械盘点：存在性 + 闸门覆盖度",
        "system": (
            "你是清单核对员，输出以报告正文为优先、推理保持简短。两件事："
            "① 逐个 skills/*/SKILL.md：正文里引用的每个相对路径（references/xxx.md、scripts/xxx.py、"
            "其它 SKILL.md）在仓库里是否存在，列出死引用。"
            "② 闸门覆盖度：列出「产数据的脚本」清单 vs「验收闸门脚本」清单（verify.sh 里调的），"
            "标出哪些产数据环节没有对应验收（有产出无闸门=下游裸奔）。"
            "输出：死引用清单 + 无闸门环节清单，每条给证据。用中文。"
        ),
        "materials": ["skills/"],
        "out": "report_D.md",
    },
}


def read_materials(paths: list[str]) -> str:
    """把材料文件读进一个带分隔头的上下文块。目录则列清单。"""
    blocks = []
    for p in paths:
        fp = REPO / p
        if fp.is_dir():
            listing = "\n".join(sorted(str(x.relative_to(REPO)) for x in fp.rglob("*") if x.is_file()))
            blocks.append(f"===== 目录清单 {p} =====\n{listing}")
            continue
        if not fp.exists():
            blocks.append(f"===== 缺失 {p} =====")
            continue
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            blocks.append(f"===== 读取失败 {p}: {e} =====")
            continue
        if len(text) > 60000:  # 单文件上限，防止打爆上下文
            text = text[:60000] + f"\n…[截断，原长 {len(text)}]"
        blocks.append(f"===== {p} =====\n{text}")
    return "\n\n".join(blocks)


def call_kimi(model: str, system: str, user: str, retries: int = 1) -> str:
    """流式调用：reasoning 模型（k3.x）会在 reasoning_content 烧大量 token，
    非流式整体读容易 600s+ 超时全丢。SSE 边收边拼，只取 content 增量（丢弃 reasoning）。"""
    key = os.environ["MOONSHOT_API_KEY"]
    body = json.dumps({
        "model": model,
        "max_tokens": 32000,
        "stream": True,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }).encode()
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(BASE, data=body, headers={
                "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            content_parts: list[str] = []
            with urllib.request.urlopen(req, timeout=900) as r:
                for raw in r:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        content_parts.append(piece)
            return "".join(content_parts)
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(10)
    raise RuntimeError(f"kimi call failed after {retries + 1} attempts: {last_err}")


def run_task(tag: str) -> str:
    t = TASKS[tag]
    print(f"[{tag}] 开始：{t['title']}（{t['model']}）", flush=True)
    ctx = read_materials(t["materials"])
    user = (f"仓库根目录材料如下（路径标注在各块头部）。\n\n{ctx}\n\n"
            f"现在执行你的审计任务。清单材料（文件路径全集）见 docs/audit/_manifest.json 的结构说明："
            f"skills/ 下 14 个 skill、references 32 个、scripts/*.py 23 个。")
    out_path = OUT / t["out"]
    try:
        report = call_kimi(t["model"], t["system"], user)
        out_path.write_text(report, encoding="utf-8")
        print(f"[{tag}] 完成 → {out_path}（{len(report)} 字）", flush=True)
        return tag
    except Exception as e:
        msg = f"# {t['title']} 审计失败\n\n{e}\n"
        out_path.write_text(msg, encoding="utf-8")
        print(f"[{tag}] 失败：{e}", flush=True)
        return tag


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="A,B,C,D", help="逗号分隔的任务标签")
    ap.add_argument("--concurrency", type=int, default=2)
    args = ap.parse_args()
    if not os.environ.get("MOONSHOT_API_KEY"):
        print("缺 MOONSHOT_API_KEY（ENV）", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    tags = [t.strip().upper() for t in args.only.split(",") if t.strip()]
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        done = list(ex.map(run_task, tags))
    print(f"\n全部完成 {done}，用时 {time.time()-t0:.0f}s")
    # 汇总
    date = time.strftime("%Y-%m-%d")
    parts = [f"# 全链路质检汇总（{date}，Kimi 远端审计）\n"]
    for tag in tags:
        rp = OUT / TASKS[tag]["out"]
        parts.append(f"\n---\n\n## {tag} · {TASKS[tag]['title']}\n\n"
                     + (rp.read_text(encoding='utf-8') if rp.exists() else "（无报告）"))
    summary = OUT / f"skill-chain-audit-{date}.md"
    summary.write_text("\n".join(parts), encoding="utf-8")
    print(f"汇总 → {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
