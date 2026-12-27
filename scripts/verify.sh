#!/usr/bin/env bash
# Hunter 统一验收门禁（2026-12-25 建立）
#
# 用途：所有工程流水线的收尾门禁——「跑起来才算数」的机器可判定形式。
# 任何一条流水线（A 小改动 / B 跨会话 / C 自主跑）收尾都必须过这里。
#
# 用法:
#   bash scripts/verify.sh              # 跑全部门禁
#   bash scripts/verify.sh --quick      # 只跑快的（跳过需要真实数据的门禁）
#   bash scripts/verify.sh --only tests # 只跑某一门禁（tests|lint|search|match）
#
# 退出码: 0 = 全绿；1 = 有门禁失败。
#
# 设计原则（对照 /pstack:correct）：
#   - 每条门禁都是「机器能跑出 PASS/FAIL」，不是「人肉看一眼」。
#   - 门禁失败必须给出可执行的修复指令，不只是报错。
#   - 门禁本身要能独立复跑（幂等），修完再跑一遍即可确认。

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || exit 1

PY="${PYTHON:-python3}"
HLC_PY="$REPO_ROOT/hunter-cli/.venv/bin/python"

QUICK=0
ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --quick) QUICK=1; shift ;;
    --only) ONLY="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1（用 --help 看用法）"; exit 2 ;;
  esac
done

FAILURES=0
RESULTS=""

# record <name> <status 0=pass 1=fail> <detail>
record() {
  local name="$1" status="$2" detail="${3:-}"
  if [ "$status" -eq 0 ]; then
    RESULTS="${RESULTS}  PASS  ${name}\n"
    printf '\033[32m  PASS\033[0m  %s\n' "$name"
  else
    RESULTS="${RESULTS}  FAIL  ${name}\n"
    printf '\033[31m  FAIL\033[0m  %s\n' "$name"
    FAILURES=$((FAILURES + 1))
  fi
  [ -n "$detail" ] && printf '        %s\n' "$detail"
  return 0
}

should_run() {
  [ -z "$ONLY" ] && return 0
  [ "$ONLY" = "$1" ] && return 0
  return 1
}

echo "=============================================="
echo " Hunter 验收门禁   $(date '+%Y-%m-%d %H:%M:%S')"
echo "=============================================="

# ---------------------------------------------------------------- 1. 单元测试
# 注意：hunter-cli/.venv 里没有 pytest，用标准库 unittest 跑。
# 这是 2026-12-25 修正过的命令——旧文档写的 `pytest tests/` 会报
# "No module named pytest"。
if should_run tests; then
  echo ""
  echo "── [1/4] hunter-cli 单元测试 ─────────────────"
  if [ ! -x "$HLC_PY" ]; then
    record "hunter-cli unit tests" 1 "找不到 $HLC_PY —— 先跑 setup.sh 或重建 venv"
  else
    OUT=$("$HLC_PY" -m unittest discover -s "$REPO_ROOT/hunter-cli/tests" 2>&1)
    if echo "$OUT" | grep -q "^OK$"; then
      record "hunter-cli unit tests" 0 "$(echo "$OUT" | grep -E '^Ran ' | tail -1)"
    else
      record "hunter-cli unit tests" 1 "$(echo "$OUT" | tail -3 | tr '\n' ' ')"
      echo "$OUT" | grep -E 'FAIL|Error' | head -10 | sed 's/^/          /'
    fi
  fi
fi

# ---------------------------------------------------------------- 2. skill lint
# 检查 skills/ 下 SKILL.md 的 frontmatter、死引用、跨文件契约、用户级一致性。
# 这是「痛点 6：少犯同样错」的落地——把约定下沉成机器检查。
if should_run lint; then
  echo ""
  echo "── [2/4] skill 一致性 lint ───────────────────"
  OUT=$("$PY" scripts/skill_lint.py 2>&1)
  RC=$?
  if [ $RC -eq 0 ]; then
    record "skill_lint" 0 "$(echo "$OUT" | grep -E '^ERRORS=' | tail -1)"
    echo "$OUT" | grep '^WARN' | sed 's/^/        WARN: /'
  else
    record "skill_lint" 1 "$(echo "$OUT" | grep -E '^ERRORS=' | tail -1)"
    echo "$OUT" | grep '^ERROR' | head -10 | sed 's/^/          /'
  fi
fi

# ------------------------------------------------- 3. 搜索回执闸门（需真实数据）
# 校验 hlc search 的回执：翻页够不够、是不是停在验证码页、公司定向有没有带 company。
# 这条只对「本轮跑过搜索」的流水线有意义，故 --quick 时跳过。
#
# 只校验「今天」的回执：历史回执属于已结案的案子（有的后来已重搜覆盖），
# 拿旧数据卡现在的流水线没有意义。可用 VERIFY_DATE=YYYY-MM-DD 指定别的日期。
if should_run search && [ "$QUICK" -eq 0 ]; then
  echo ""
  echo "── [3/4] 搜索回执闸门 ───────────────────────"
  VD="${VERIFY_DATE:-$(date '+%Y-%m-%d')}"
  RECEIPTS=$(ls candidates/_lists/${VD}_*hlc搜索*.json 2>/dev/null | grep -v '^$' || true)
  if [ -z "$RECEIPTS" ]; then
    echo "        （${VD} 无搜索回执，跳过 —— 本轮没跑过 hlc search）"
  else
    OUT=$("$PY" scripts/search_gate_check.py $RECEIPTS 2>&1)
    if [ $? -eq 0 ]; then
      record "搜索回执闸门" 0 "$(echo "$OUT" | tail -1)"
    else
      record "搜索回执闸门" 1 "$(echo "$OUT" | tail -1)"
      echo "$OUT" | grep -A1 '^\[FAIL\]' | head -12 | sed 's/^/          /'
      echo "          修复：对应回执对应的搜索用 --pages 2~3 重搜"
    fi
  fi
fi

# ------------------------------------------- 4. 跨 harness skill 接线（配置一致性）
# 检查两件事：
#   a) Claude Code 侧：项目级 .claude/skills 软链指向仓库 skills/（招聘 skill 两边都能用）
#   b) DSH 侧：~/.dsh/vendor-skills 存在，且 profile 的 preset 覆盖里 customSkillDirs
#      带上了这两个目录（Matt/pstack 在 DSH 里能用）
# 插件自动更新后如果软链断了、或 preset 被覆盖层冲掉，这里会报出来。
if should_run wiring; then
  echo ""
  echo "── [4/4] 跨 harness skill 接线 ───────────────"
  WIRE_ERR=""
  # a) Claude Code 侧软链
  if [ ! -L "$REPO_ROOT/.claude/skills" ]; then
    WIRE_ERR="${WIRE_ERR}\n          .claude/skills 不是软链（Claude Code 读不到仓库 skills/）"
  elif [ "$(readlink "$REPO_ROOT/.claude/skills")" != "../skills" ]; then
    WIRE_ERR="${WIRE_ERR}\n          .claude/skills 指向错误: $(readlink "$REPO_ROOT/.claude/skills")"
  fi
  # b) DSH 侧 vendor skills
  for d in "$HOME/.dsh/vendor-skills/matt-skills" "$HOME/.dsh/vendor-skills/pstack-skills"; do
    if [ ! -d "$d" ]; then
      WIRE_ERR="${WIRE_ERR}\n          缺少 $d —— 跑 bash scripts/sync_vendor_skills.sh"
    fi
  done
  # c) DSH profile 的 preset 覆盖里是否带上了这两个目录
  PROFILE_PATCH="$HOME/.dsh/profiles/web/cordis.patch.yml"
  if [ ! -f "$PROFILE_PATCH" ]; then
    WIRE_ERR="${WIRE_ERR}\n          缺少 $PROFILE_PATCH"
  else
    for d in matt-skills pstack-skills; do
      if ! grep -q "vendor-skills/$d" "$PROFILE_PATCH"; then
        WIRE_ERR="${WIRE_ERR}\n          profile preset 覆盖里没有 $d —— 跑 node scripts/sync_dsh_preset.mjs"
      fi
    done
  fi
  if [ -z "$WIRE_ERR" ]; then
    record "跨 harness skill 接线" 0 "Claude Code 软链 ✓ / DSH vendor+preset ✓"
  else
    record "跨 harness skill 接线" 1 "接线断了"
    printf "$WIRE_ERR\n"
  fi
fi

# ---------------------------------------------------------------- 汇总
echo ""
echo "=============================================="
if [ "$FAILURES" -eq 0 ]; then
  echo -e "\033[32m 全部门禁通过 ✓\033[0m"
  echo "=============================================="
  exit 0
else
  echo -e "\033[31m $FAILURES 条门禁失败 ✗\033[0m"
  echo "=============================================="
  exit 1
fi
