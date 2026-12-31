import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { once } from 'node:events'
import { chmodSync, existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { prepare } from '../../.build/srt-host/sandbox.mjs'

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
    const sandbox = await prepare({ project, home, account, executable, guard }, [],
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
