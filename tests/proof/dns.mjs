import assert from 'node:assert/strict'
import { once } from 'node:events'
import { realpathSync } from 'node:fs'
import { join } from 'node:path'
import { prepare } from '../../.build/srt-host/sandbox.mjs'

// A fixed public example name. Do not send arbitrary labels or user data.
const script = `require('node:dns').lookup('example.com', (error, address) => {
  console.log(error ? 'unresolved' : address ? 'resolved' : 'unknown')
})`
const root = process.env.HOME
let callbacks = 0
const sandbox = await prepare({
  project: join(root, 'project'), home: join(root, 'home'),
  executable: realpathSync(process.execPath), guard: realpathSync('.build'),
}, ['-e', script], async () => { callbacks++; return false }, async () => {
  callbacks++
  return { action: 'deny' }
})
try {
  const child = sandbox.start()
  child.stdin.end()
  const timeout = setTimeout(() => child.kill('SIGKILL'), 12000)
  timeout.unref()
  let output = ''
  child.stdout.on('data', data => { output += data })
  child.stderr.resume()
  const [code] = await once(child, 'close')
  assert.equal(code, 0)
  const outcome = output.trim()
  assert.match(outcome, /^(unresolved|resolved|unknown)$/)
  console.log(JSON.stringify({ lookups: 1, callbacks, outcome, dnsCoverage: 'unknown' }))
} finally {
  await sandbox.close()
}
