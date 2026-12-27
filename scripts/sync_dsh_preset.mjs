#!/usr/bin/env node
// 生成 DSH profile 的 preset 覆盖，把 Matt / pstack 的 skill 挂进 DSH。
//
// 为什么不能直接 patch `id: skill-filesystem`：
//   DSH 的 web/desktop surface 里，Host 层有一行 skill-filesystem（disabled: true），
//   真正生效的是 agent preset 内部 plugins 列表里的那一行。顶层 patch 按 id 只能改到
//   Host 那行（无效），改不到 preset 的子行。官方做法（compositions.md
//   「Change a shipped preset」）是：整体覆盖 preset 声明行（preset-standard），
//   重写它完整的 config。
//
// 为什么不用 YAML 库做往返：
//   出厂 preset 含 4 处 `!!js` 标签（DSH Loader 的 JS 表达式标签）。YAML 库解析得了，
//   但 stringify 不会写回自定义 tag，往返一次就丢掉全部 4 处 —— 其中两处是
//   `disabled: !!js process.platform === 'win32'` 这类判定、一处是 bundled skills
//   路径表达式。丢掉它们会静默破坏整个 preset。
//   所以改成文本级手术：原文逐行保留，只在 customSkillDirs 列表末尾插入两行。
//
// 幂等：可重复执行。升级 DSH 后重跑一次即可跟上新的出厂 preset。

import { readFileSync, writeFileSync, existsSync, mkdirSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const HARNESS = process.env.DSH_HARNESS ?? join(homedir(), 'deepseek-harness')

// DSH_PROFILE 可能是 profile 名（'web'）也可能是目录路径，两种都支持
const profileEnv = process.env.DSH_PROFILE
const PROFILE_DIR = profileEnv
  ? (profileEnv.includes('/') || profileEnv.includes('\\')
    ? profileEnv
    : join(homedir(), '.dsh', 'profiles', profileEnv))
  : join(homedir(), '.dsh', 'profiles', 'web')

const PROFILE_PATCH = join(PROFILE_DIR, 'cordis.patch.yml')
const PRESET_DIR = join(HARNESS, 'packages', 'bundle', 'web-app', 'presets')
// 所有出厂 preset 都要覆盖 —— 会话可能用 standard / chat / ptc 任意一个，
// 每个 preset 各自带一份 skill-filesystem 行，只改一个会导致换 preset 就失效。
const PRESET_FILES = ['standard', 'chat', 'ptc', 'cordis', 'minimal']
  .map((n) => join(PRESET_DIR, `${n}.patch.yml`))
  .filter((f) => existsSync(f))

const MATT_DIR = join(homedir(), '.dsh', 'vendor-skills', 'matt-skills')
const PSTACK_DIR = join(homedir(), '.dsh', 'vendor-skills', 'pstack-skills')

for (const d of [MATT_DIR, PSTACK_DIR]) {
  if (!existsSync(d)) {
    console.error(`缺少 ${d} —— 先跑 bash scripts/sync_vendor_skills.sh`)
    process.exit(1)
  }
}
if (PRESET_FILES.length === 0) {
  console.error(`找不到出厂 preset 目录: ${PRESET_DIR}`)
  console.error('（DSH 版本可能不同，路径需调整）')
  process.exit(1)
}

console.log(`出厂 preset 目录: ${PRESET_DIR}`)
console.log(`目标 profile: ${PROFILE_PATCH}`)

// ── 步骤 1：在出厂 preset 文本里定位 skill-filesystem 的 customSkillDirs 列表 ──
// 出厂结构（standard.patch.yml）：
//   - insert:
//       - id: preset-standard
//         config:
//           plugins:
//             - id: skill-filesystem
//               name: '...'
//               config:
//                 customSkillDirs:
//                   - !!js ...
// 我们要在这个列表末尾追加两行。

function findSkillFilesystemDirs(lines) {
  // 找到 "plugins:" 行
  let pluginsIdx = -1
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() === 'plugins:') { pluginsIdx = i; break }
  }
  if (pluginsIdx === -1) return null

  // 在 plugins 列表里找 skill-filesystem
  let sfIdx = -1
  for (let i = pluginsIdx + 1; i < lines.length; i++) {
    const l = lines[i]
    if (l.trim() === '') continue
    const indent = l.length - l.trimStart().length
    if (indent <= 6) break              // 出了 plugins 列表
    if (l.trim() === '- id: skill-filesystem') { sfIdx = i; break }
  }
  if (sfIdx === -1) return null

  // 在该 skill-filesystem 块里找 customSkillDirs
  let cdIdx = -1
  for (let i = sfIdx + 1; i < lines.length; i++) {
    const l = lines[i]
    if (l.trim() === '') continue
    const indent = l.length - l.trimStart().length
    if (indent <= 10) break             // 出了 skill-filesystem 块
    if (l.trim() === 'customSkillDirs:') { cdIdx = i; break }
  }
  if (cdIdx === -1) return null

  // 列表项的结束位置（下一行缩进 <= customSkillDirs 的缩进）
  const cdIndent = lines[cdIdx].length - lines[cdIdx].trimStart().length
  let end = cdIdx + 1
  let lastItem = cdIdx
  for (let i = cdIdx + 1; i < lines.length; i++) {
    const l = lines[i]
    if (l.trim() === '') { end = i + 1; continue }
    const indent = l.length - l.trimStart().length
    if (indent <= cdIndent) { end = i; break }
    lastItem = i
    end = i + 1
  }
  return { cdIdx, end, lastItem, cdIndent }
}

// 生成单个 preset 的覆盖块文本
function buildOverrideBlock(shippedText, presetName) {
  const lines = shippedText.split('\n')
  const found = findSkillFilesystemDirs(lines)
  if (!found) return null

  // plugins: 列表的起始行（customSkillDirs 之前的行都要保留，含 disabled: !!js）
  const pluginsLineIdx = lines.findIndex((l) => l.trim() === 'plugins:')
  if (pluginsLineIdx === -1) return null

  // 出厂 preset 声明的 id（standard.patch.yml → preset-standard / preset-chat ...）
  let declId = `preset-${presetName}`
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(/^\s*- id: (preset-[a-z]+)\s*$/)
    if (m) { declId = m[1]; break }
  }

  const blockLines = []
  blockLines.push(`- id: ${declId}`)
  blockLines.push("  name: '@deepseek-ai/dsh-agent-preset'")
  blockLines.push('  config:')
  blockLines.push(`    id: ${presetName}`)
  blockLines.push('    order: 1')
  blockLines.push('    plugins:')

  const pluginsStart = pluginsLineIdx
  // 找到出厂 preset 声明的结束（下一个 "- id:" 顶层项或文件尾）
  let presetEnd = lines.length
  for (let i = pluginsStart + 1; i < lines.length; i++) {
    const l = lines[i]
    if (l.trim() === '') continue
    const indent = l.length - l.trimStart().length
    if (indent <= 8) { presetEnd = i; break }
  }

  // 出厂列表项是 10 空格缩进的 "- id: xxx"；覆盖块里用 6 空格
  const itemIndent = 10
  const newIndent = 6
  for (let i = pluginsStart + 1; i < presetEnd; i++) {
    let l = lines[i]
    if (l.trim() === '') continue
    const indent = l.length - l.trimStart().length
    if (indent >= itemIndent) {
      l = ' '.repeat(newIndent) + l.slice(itemIndent)
    }
    // 追加两个目录：插在 customSkillDirs 列表末尾
    if (i === found.lastItem) {
      blockLines.push(l)
      const listIndent = newIndent + (found.cdIndent - itemIndent) + 2
      blockLines.push(' '.repeat(listIndent) + `- ${MATT_DIR}`)
      blockLines.push(' '.repeat(listIndent) + `- ${PSTACK_DIR}`)
      continue
    }
    blockLines.push(l)
  }
  return blockLines.join('\n') + '\n'
}

// ── 步骤 2：为每个出厂 preset 生成覆盖块 ──
const blocks = []
for (const file of PRESET_FILES) {
  const presetName = file.split('/').pop().replace('.patch.yml', '')
  const text = readFileSync(file, 'utf8')
  const block = buildOverrideBlock(text, presetName)
  if (block) {
    blocks.push({ presetName, block })
    console.log(`  ✓ ${presetName}: 已生成覆盖`)
  } else {
    console.log(`  - ${presetName}: 没有 skill-filesystem 行，跳过`)
  }
}
if (blocks.length === 0) {
  console.error('没有任何 preset 生成了覆盖')
  process.exit(1)
}

// ── 步骤 3：写回 profile patch（替换已有的同名覆盖，或追加）──
mkdirSync(PROFILE_DIR, { recursive: true })
let profileText = existsSync(PROFILE_PATCH) ? readFileSync(PROFILE_PATCH, 'utf8') : ''

for (const { block } of blocks) {
  const marker = block.split('\n')[0]        // '- id: preset-xxx'
  const idx = profileText.indexOf(marker)
  if (idx !== -1) {
    // 找到该覆盖块的结束（下一个顶层 "- id:" 或 "- insert:" 行）
    const rest = profileText.slice(idx + marker.length)
    const m = rest.match(/\n(?=- id: |- insert:)/)
    const end = m ? idx + marker.length + m.index + 1 : profileText.length
    profileText = profileText.slice(0, idx) + block + profileText.slice(end)
  } else {
    if (profileText.trim() !== '') profileText = profileText.replace(/\n*$/, '\n\n')
    profileText += block
  }
}

writeFileSync(PROFILE_PATCH, profileText)

// ── 步骤 4：验证每个 preset 覆盖块里的 `!!js` 与出厂一致 ──
// 基线只算实际生成了覆盖的那些 preset（chat/minimal 没有 skill-filesystem 行，
// 不参与比较）；profile 里原有的其它 !!js 不算在内。
const after = readFileSync(PROFILE_PATCH, 'utf8')
for (const { presetName, block } of blocks) {
  const declId = block.split('\n')[0].replace('- id: ', '')
  const shippedFile = PRESET_FILES.find((f) => f.endsWith(`/${presetName}.patch.yml`))
  const shippedJs = (readFileSync(shippedFile, 'utf8').match(/!!js/g) ?? []).length
  const blockJs = (block.match(/!!js/g) ?? []).length
  if (blockJs !== shippedJs) {
    console.error(`✗ ${presetName}: !!js 表达式丢失 —— 出厂 ${shippedJs} 处 → 覆盖 ${blockJs} 处`)
    process.exit(1)
  }
  // 确认 profile 里落地的就是这个块
  const idx = after.indexOf(`- id: ${declId}`)
  if (idx === -1) {
    console.error(`✗ ${presetName}: profile 里找不到覆盖块`)
    process.exit(1)
  }
}
const afterJs = (after.match(/!!js/g) ?? []).length

console.log(`✓ 已写入 ${blocks.length} 个 preset 覆盖`)
console.log(`  customSkillDirs 追加: ${MATT_DIR}`)
console.log(`                       ${PSTACK_DIR}`)
console.log(`✓ !!js 表达式逐 preset 校验通过（profile 共 ${afterJs} 处）`)
