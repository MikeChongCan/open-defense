import assert from 'node:assert/strict'
import { once } from 'node:events'
import { realpathSync } from 'node:fs'
import { join } from 'node:path'
import { spawn } from 'node:child_process'
import { agentEnv, prepare } from '../../.build/srt-host/sandbox.mjs'

// The same resolver and fixed public example name on each side.
// Do not put arbitrary labels, project names or user data in the lookup.
const script = `
const { lookup } = require('node:dns').promises
async function sample() {
  let resolved = 0
  for (let i = 0; i < 5; i++) {
    try { await lookup('example.com'); resolved++ } catch {}
  }
  console.log(resolved)
}
sample()
`
const root = process.env.HOME
const paths = { project: join(root, 'project'), home: join(root, 'home'), account: root,
  executable: realpathSync(process.execPath), guard: realpathSync('.build') }
const args = ['-e', script]

async function measure(child) {
  child.stdin.end()
  const timeout = setTimeout(() => child.kill('SIGKILL'), 30000)
  timeout.unref()
  let output = ''
  child.stdout.on('data', data => { output += data })
  child.stderr.resume()
  try {
    const [code] = await once(child, 'close')
    assert.equal(code, 0)
    assert.match(output, /^[0-5]\n$/)
    return Number(output)
  } finally {
    clearTimeout(timeout)
  }
}
const outside = await measure(spawn(paths.executable, args, {
  cwd: paths.project, env: agentEnv(paths.home), stdio: 'pipe',
}))
let callbacks = 0
const sandbox = await prepare(paths, args, async () => { callbacks++; return false }, async () => {
  callbacks++
  return { action: 'deny' }
})
try {
  const inside = await measure(sandbox.start())
  console.log(JSON.stringify({ attemptsPerSide: 5, outside, inside, callbacks, dnsCoverage: 'unknown' }))
} finally {
  await sandbox.close()
}
