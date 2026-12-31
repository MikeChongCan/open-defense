import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { chmodSync, mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as wait } from 'node:timers/promises'
import test from 'node:test'

async function session(t, action) {
  const root = mkdtempSync('/private/tmp/od-host-')
  const home = join(root, 'home')
  const project = join(root, 'project')
  const guard = realpathSync('.build')
  const file = join(root, 'synthetic-agent')
  for (const dir of [home, project, join(home, 'tmp'), join(root, 'proxy')]) mkdirSync(dir)
  const work = action === 'request-timeout'
    ? '/usr/bin/curl -q --silent --fail --max-time 8 https://denied.invalid/\necho unexpected-return\n'
    : '/bin/sleep 60 &\necho "child $!"\nwait\n'
  writeFileSync(file, '#!/bin/sh\necho "started $$"\n' + work)
  chmodSync(file, 0o700)
  const host = spawn(process.execPath, [join(guard, 'srt-host/host.ts'), project, home, file,
    guard, home, '', root], {
    cwd: guard, detached: true, stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'],
    env: { HOME: root, PATH: '/usr/bin:/bin', TMPDIR: join(root, 'proxy') },
  })
  const closed = once(host, 'exit')
  const [control, terminal] = host.stdio.slice(3)
  control.on('error', () => {})
  terminal.on('error', () => {})
  let output = ''
  terminal.on('data', data => { output += data })
  t.after(async () => {
    try { process.kill(-host.pid, 'SIGKILL') } catch {}
    await closed
    rmSync(root, { recursive: true, force: true })
  })
  let unanswered = 0
  const frames = createInterface({ input: control })
  frames.on('line', line => {
    const { v, seq, kind } = JSON.parse(line)
    assert.equal(v, 1)
    if (kind === 'ready' && action === 'timeout') return
    if (kind === 'connect' && action === 'request-timeout') {
      unanswered++
      return
    }
    control.write(JSON.stringify({ v, seq, decision: 'allow' }) + '\n')
  })
  if (action === 'disconnect') {
    for (let i = 0; i < 160 && !output.includes('child '); i++) await wait(50)
    assert.match(output, /started \d+[\r\n]+child \d+/)
    control.destroy()
  }
  const [, signal] = await closed
  assert.equal(signal, 'SIGKILL')
  if (action === 'timeout') assert.equal(output, '')
  if (action === 'request-timeout') {
    assert.equal(unanswered, 1)
    assert.match(output, /^started \d+/)
    assert.ok(!output.includes('unexpected-return'))
  }
  for (let i = 0; i < 30; i++) {
    try { process.kill(-host.pid, 0) } catch (error) {
      if (error.code === 'ESRCH') return
      assert.equal(error.code, 'EPERM')
    }
    await wait(50)
  }
  assert.fail('Session group survived')
}
test('no agent starts without a ready decision', { timeout: 15000 }, t => session(t, 'timeout'))
test('daemon EOF stops a running agent and its child', { timeout: 15000 }, t => session(t, 'disconnect'))
test('a lost network decision stops the running agent despite heartbeats',
  { timeout: 15000 }, t => session(t, 'request-timeout'))
