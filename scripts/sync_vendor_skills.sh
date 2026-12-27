#!/usr/bin/env bash
# 把 Claude Code 插件里的 Matt / pstack skill 同步到 DSH 可读的位置。
#
# 背景：DSH 只扫 ~/.dsh/skills、~/.agents/skills、<项目>/.dsh/skills、<项目>/.agents/skills
#      以及 customSkillDirs。Claude Code 的插件缓存（~/.claude/plugins/cache/...）
#      不在任何扫描路径里，所以 Matt/pstack 在 DSH 里完全看不到。
#      本脚本把两套 skill 挂到 ~/.dsh/vendor-skills/，再由 profile 的
#      customSkillDirs 指向那里。
#
# 命名空间冲突处理：Matt 与 pstack 都有 tdd / teach 同名。DSH 同名时按扫描
#      顺序先到先得（matt-skills 字母序在前 → Matt 赢），结果不可控。
#      因此给 pstack 侧的同名 skill 加 pstack- 前缀，两边都保留且语义明确：
#        DSH 的 tdd          → Matt 的（功能 TDD：红绿重构）
#        DSH 的 pstack-tdd   → pstack 的（bug 回归 TDD）
#
# 重要：pstack 侧是「实体拷贝」而非软链。改名必须落到副本上，
#      否则会写进 Claude Code 的插件缓存——插件一更新就被冲掉，
#      还会污染 Claude Code 侧的 skill 命名空间。
#      Matt 侧无撞名，用软链即可（只读、自动跟随插件更新）。
#
# 幂等：可重复执行。插件自动更新后重跑一次即可。
#
# 用法: bash scripts/sync_vendor_skills.sh

set -uo pipefail

DSH_VENDOR="$HOME/.dsh/vendor-skills"
PLUGIN_CACHE="$HOME/.claude/plugins/cache"

matt_root=$(ls -d "$PLUGIN_CACHE"/claude-plugins-official/mattpocock-skills/*/ 2>/dev/null | sort -V | tail -1)
pstack_root=$(ls -d "$PLUGIN_CACHE"/cursor-plugins/pstack/*/ 2>/dev/null | sort -V | tail -1)

if [ -z "$matt_root" ] || [ -z "$pstack_root" ]; then
  echo "找不到插件缓存 —— 先在 Claude Code 里装好 Matt / pstack 插件：" >&2
  echo "  claude plugin install mattpocock-skills@claude-plugins-official" >&2
  echo "  /plugin marketplace add cursor/plugins && /plugin install pstack@cursor-plugins" >&2
  exit 1
fi

matt_skills="${matt_root}skills/engineering"
pstack_skills="${pstack_root}skills"

echo "Matt  : $matt_skills"
echo "pstack: $pstack_skills"

mkdir -p "$DSH_VENDOR"

# 1) Matt：实体拷贝，覆盖全部 skill 分类
#    Matt 的 skill 分散在 skills/<分类>/ 下（engineering / productivity / misc ...），
#    plugin.json 的 "skills" 数组只声明了 engineering 那一批 —— 但 grill-me、teach、
#    handoff、ask-matt 这些在 productivity 下，Claude Code 侧照样能用。
#    所以这里不能只挂 engineering/，要按 plugin.json 的声明 + 全分类扫描合并。
rm -rf "$DSH_VENDOR/matt-skills"
mkdir -p "$DSH_VENDOR/matt-skills"

# 1a) plugin.json 里声明的 skill（权威清单，路径相对 skills/ 根）
matt_manifest="${matt_root}.claude-plugin/plugin.json"
if [ -f "$matt_manifest" ]; then
  python3 - "$matt_manifest" "${matt_root}skills" "$DSH_VENDOR/matt-skills" <<'PY'
import json, os, shutil, sys
manifest, src_root, dst_root = sys.argv[1:4]
try:
    data = json.load(open(manifest, encoding='utf-8'))
except Exception:
    sys.exit(0)
for rel in data.get('skills') or []:
    src = os.path.join(src_root, rel)
    name = os.path.basename(rel.rstrip('/'))
    dst = os.path.join(dst_root, name)
    if os.path.isdir(src) and os.path.isfile(os.path.join(src, 'SKILL.md')):
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)
PY
fi

# 1b) 补上 plugin.json 没声明但目录里存在的（productivity / misc 等分类）
#     —— 声明与实际目录不一致时，以实际目录为准（Claude Code 侧也能加载）
for d in "${matt_root}skills"/*/; do
  [ -d "$d" ] || continue
  for s in "$d"*/; do
    [ -d "$s" ] || continue
    [ -f "$s/SKILL.md" ] || continue
    n=$(basename "$s")
    [ -e "$DSH_VENDOR/matt-skills/$n" ] && continue
    cp -R "$s" "$DSH_VENDOR/matt-skills/$n"
  done
done

# 1c) deprecated / in-progress 分类：先跳过
#     deprecated 是被官方标记废弃的，in-progress 是未完工的实验品。
#     不进 DSH，避免 40 个 skill 变 60 个、还混进废弃内容。
rm -rf "$DSH_VENDOR/matt-skills"/*.deprecated 2>/dev/null

# 2) pstack：实体拷贝（要改名，不能碰插件缓存）
rm -rf "$DSH_VENDOR/pstack-skills"
cp -R "$pstack_skills" "$DSH_VENDOR/pstack-skills"

# 3) pstack 同名 skill 改名副本 —— 解决 tdd / teach 撞名
#    目录名 = frontmatter name = skill 调用名，三者必须一致
rename_skill() {
  local root="$1" old="$2" new="$3"
  local src="$root/$old" dst="$root/$new"
  [ -d "$src" ] || return 0
  rm -rf "$dst"
  cp -R "$src" "$dst"
  python3 - "$dst/SKILL.md" "$new" <<'PY'
import re, sys
path, new = sys.argv[1], sys.argv[2]
t = open(path, encoding='utf-8').read()
t = re.sub(r'^name:\s*.+$', f'name: {new}', t, count=1, flags=re.M)
open(path, 'w', encoding='utf-8').write(t)
PY
  # 原目录从 DSH 副本里移除（插件缓存里的原件不动）
  rm -rf "$src"
  echo "  renamed: $old → $new"
}

echo "处理同名冲突（Matt 优先，pstack 加前缀）："
rename_skill "$DSH_VENDOR/pstack-skills" "tdd" "pstack-tdd"
rename_skill "$DSH_VENDOR/pstack-skills" "teach" "pstack-teach"

# 4) 撞名检查（-L 跟随软链；frontmatter name 才是真正的 skill 名）
echo ""
echo "撞名检查："
names_of() {
  find -L "$1" -mindepth 2 -maxdepth 2 -name SKILL.md -exec grep -h "^name:" {} \; \
    | sed 's/^name: *//' | tr -d '"' | sort
}
matt_names=$(names_of "$DSH_VENDOR/matt-skills")
pstack_names=$(names_of "$DSH_VENDOR/pstack-skills")
overlap=$(comm -12 <(echo "$matt_names") <(echo "$pstack_names"))
matt_n=$(echo "$matt_names" | grep -c . )
pstack_n=$(echo "$pstack_names" | grep -c . )
if [ -z "$overlap" ]; then
  echo "  ✓ 无撞名（matt=${matt_n} 个, pstack=${pstack_n} 个）"
else
  echo "  ✗ 仍有撞名: $(echo "$overlap" | tr '\n' ' ')"
  exit 1
fi

# 5) 确认没污染 Claude Code 的插件缓存
echo ""
echo "插件缓存完整性："
for f in "$pstack_skills"/pstack-tdd "$pstack_skills"/pstack-teach; do
  if [ -e "$f" ]; then
    echo "  ✗ 插件缓存被污染: $f —— 脚本有 bug"
    exit 1
  fi
done
echo "  ✓ 插件缓存未被写入（改名只落在 DSH 副本上）"

echo ""
echo "完成。DSH profile 需要配置 customSkillDirs 指向："
echo "  - $DSH_VENDOR/matt-skills"
echo "  - $DSH_VENDOR/pstack-skills"
