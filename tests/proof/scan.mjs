// Time the project scan on synthetic folders. The folder counts are from a large real profile.
import { mkdirSync, symlinkSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { monitorEventLoopDelay } from 'node:perf_hooks'
import { projectRules } from '../../.build/test/srt-host/git.mjs'
import { accountHome } from '../../.build/test/srt-host/account.mjs'
import { protectedNames, writableState } from '../../.build/test/srt-host/sandbox.mjs'

const root = accountHome()
const profile = {
  '.claude': { plugins: 13006, skills: 3686, projects: 3019, 'session-env': 1573, other: 761 },
  '.codex': { worktrees: 14586, plugins: 1091, 'contained-homes': 538, '.other': 25032 },
  '.agents': { skills: 1004 },
}
const links = { '.claude': 306, '.codex': 316, '.agents': 24 }

/** Folders of 20, each with four files, as in a package tree. */
function tree(base, count) {
  const folders = []
  for (let i = 0; i < count; i++) {
    const folder = i < 20 ? join(base, 'f' + i) : join(folders[Math.floor(i / 20) - 1], 'f' + i)
    mkdirSync(folder, { recursive: true })
    for (let file = 0; file < 4; file++) writeFileSync(join(folder, 'file' + file), '')
    folders.push(folder)
  }
  return folders
}

async function measure(name, project) {
  for (let turn = 1; turn <= 3; turn++) {
    const stall = monitorEventLoopDelay({ resolution: 5 })
    stall.enable()
    const start = performance.now()
    let result
    try {
      const { places } = await projectRules(project, root, protectedNames, writableState, 120000)
      result = places.length + ' rules'
    } catch (error) { result = error.outcome }
    const time = performance.now() - start
    stall.disable()
    console.log(JSON.stringify({ name, turn, ms: Math.round(time), stallMs: Math.round(stall.max / 1e6), result }))
  }
}

const crowded = join(root, 'crowded')
for (const folder of ['store', '.claude/skills/s']) mkdirSync(join(crowded, folder), { recursive: true })
for (let i = 0; i < 2100; i++) {
  mkdirSync(join(crowded, 'store/p' + i))
  writeFileSync(join(crowded, 'store/p' + i, 'index.js'), '')
  symlinkSync('../../../store/p' + i, join(crowded, '.claude/skills/s/p' + i))
}
await measure('2,100 links', crowded)
const separate = join(root, 'separate')
mkdirSync(join(separate, '.claude/rules'), { recursive: true })
for (let i = 0; i < 2001; i++) {
  mkdirSync(join(separate, 'f' + i))
  writeFileSync(join(separate, 'f' + i, 'file'), '')
  symlinkSync('../../f' + i + '/file', join(separate, '.claude/rules/' + i))
}
await measure('2,001 separate targets', separate)
for (const [agent, parts] of Object.entries(profile)) {
  const folders = Object.entries(parts).flatMap(([name, count]) => tree(join(root, agent, name), count))
  for (let i = 0; i < links[agent]; i++)
    symlinkSync(folders[(i * 37) % folders.length], join(folders[(i * 53) % folders.length], 'link' + i))
}
await measure('large profile', join(root, 'project'))
