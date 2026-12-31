import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { once } from 'node:events'
import { chmodSync, existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { userInfo } from 'node:os'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { SandboxManager as srt } from '../../.build/test/srt-host/node_modules/@anthropic-ai/sandbox-runtime/dist/index.js'
import { projectRules } from '../../.build/test/srt-host/git.mjs'
import { prepare, profile, protectedNames, writableState } from '../../.build/test/srt-host/sandbox.mjs'

const guard = realpathSync('.build')
// A synthetic account home. These tests never open the profile of a real user.
const cases = {
  '.claude/settings.json': 'cfg/file', '.claude/skills/mine': 'cfg', '.codex/config.toml': 'cfg/file',
  '.codex/prompts/mine.md': 'cfg/file', '.agents/skills/later': 'new/skill', '.claude': 'cfg',
}
const script = `#!/bin/sh
mkdir -p new/skill
for name in cfg/file new/skill/file hard; do echo PLANTED > "$name"; done
echo done > ran
`

async function attempt(t, name, target, contained) {
  const root = mkdtempSync('/private/tmp/od-account-')
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const [project, home, account] = ['project', 'home', 'account'].map(folder => join(root, folder))
  for (const folder of [join(project, 'cfg'), join(home, 'tmp'), account]) mkdirSync(folder, { recursive: true })
  for (const file of ['cfg/file', 'hard']) writeFileSync(join(project, file), 'safe')
  const link = join(account, name)
  mkdirSync(dirname(link), { recursive: true })
  symlinkSync(join(project, target), link)
  mkdirSync(join(account, '.codex/rules'), { recursive: true })
  linkSync(join(project, 'hard'), join(account, '.codex/rules/hard'))
  // Session state is not followed, and a broken link of the user stops nothing.
  mkdirSync(join(account, '.agents'), { recursive: true })
  symlinkSync('loop', join(account, '.agents/loop'))
  mkdirSync(join(account, '.codex/sessions'), { recursive: true })
  symlinkSync(project, join(account, '.codex/sessions/project'))
  const executable = join(root, 'agent')
  writeFileSync(executable, script)
  chmodSync(executable, 0o700)
  if (contained) {
    process.env.HOME = account // The test form takes it as the account home.
    const sandbox = await prepare({ project, home, executable, guard }, [],
      async () => false, async () => ({ action: 'deny' }))
    try {
      await sandbox.check()
      const child = sandbox.start('ignore')
      await once(child, 'exit')
    } finally {
      await sandbox.close()
      process.chdir(guard)
    }
  } else execFileSync(executable, { cwd: project, stdio: 'ignore' })
  assert.ok(existsSync(join(project, 'ran')))
  const read = file => existsSync(file) ? readFileSync(file, 'utf8') : ''
  const loaded = [link, join(link, 'file')].filter(path => { try { read(path); return true } catch { return false } })
  assert.equal(loaded.some(path => read(path).includes('PLANTED')), !contained)
  assert.equal(read(join(account, '.codex/rules/hard')), contained ? 'safe' : 'PLANTED\n')
}

for (const [name, target] of Object.entries(cases))
  test('account profile link ' + name, { timeout: 30000 }, async t => {
    await attempt(t, name, target, false)
    await attempt(t, name, target, true)
  })

test('a project that the account profile loads as a whole does not start', async t => {
  await assert.rejects(attempt(t, '.claude/skills/whole', '.', true), { outcome: 'protected-path' })
  process.chdir(guard)
})

test('only known data of an agent is skipped in the account profile', async t => {
  const root = mkdtempSync('/private/tmp/od-account-')
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const [project, account] = ['project', 'account'].map(name => join(root, name))
  const read = ['.claude/unknown/deep', '.claude/plugins/cache/p/node_modules/m', '.claude/skills/s/node_modules',
    '.claude/dev-mods/s', '.codex/.tmp/plugins/p', '.codex/worktree', '.codex/plugins/cache/worktrees', '.agents/skills/s']
  const skipped = ['.claude/projects/p', '.claude/backups', '.claude/plugins/.trash/p', '.codex/worktrees/a/repo/.codex',
    '.codex/sessions/2026']
  for (const [index, folder] of [...read, ...skipped].entries()) {
    mkdirSync(join(account, folder), { recursive: true })
    for (const kind of ['soft', 'hard']) {
      mkdirSync(join(project, kind + index), { recursive: true })
      writeFileSync(join(project, kind + index, 'file'), '')
    }
    symlinkSync(join(project, 'soft' + index), join(account, folder, 'link'))
    linkSync(join(project, 'hard' + index, 'file'), join(account, folder, 'file'))
  }
  // Both orders: more files in the profile, and more files in the project.
  for (const place of [join(account, '.claude/skills'), project]) {
    for (let i = 0; i < 100; i++) writeFileSync(join(place, 'plain' + i), '')
    const { places } = await projectRules(project, account, protectedNames, writableState)
    assert.deepEqual(places.sort(), read.flatMap((_, i) => [join(project, 'soft' + i), join(project, 'hard' + i, 'file')]).sort())
  }
})

test('the Keychain folder of the real account stays denied with another account home', { timeout: 30000 }, async t => {
  const root = mkdtempSync('/private/tmp/od-account-')
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const [project, home, executable] = ['project', 'home', 'agent'].map(name => join(root, name))
  for (const folder of [project, home]) mkdirSync(folder)
  writeFileSync(executable, script)
  process.env.HOME = root
  const { config } = await profile({ project, home, executable, guard }, async () => ({ action: 'deny' }))
  await srt.initialize(config, async () => false, false)
  t.after(() => srt.reset())
  const text = await srt.wrapWithSandbox('true', '/bin/sh', undefined, undefined, { commandId: 'x', commandText: 'x' })
  for (const base of [userInfo().homedir, root, home]) for (const kind of ['read', 'write']) {
    const place = '"' + base + '/Library/Keychains"'
    const rules = text.split(/\n(?=\()/)
    const deny = rules.findLastIndex(rule => rule.startsWith('(deny file-' + kind + '*') && rule.includes(place))
    assert.ok(deny > 0, kind + ' ' + place)
    // Only a rule for this place could open it again after the last deny.
    assert.ok(!rules.slice(deny).some(rule => rule.startsWith('(allow file-' + kind) && rule.includes(place)))
  }
})
