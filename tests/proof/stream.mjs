import assert from 'node:assert/strict'
import { once } from 'node:events'
import { readFileSync, copyFileSync, readdirSync, realpathSync } from 'node:fs'
import { createServer } from 'node:https'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { setDefaultCACertificates } from 'node:tls'
import { setTimeout as wait } from 'node:timers/promises'
import { generateCa } from '../../.build/srt-host/node_modules/@anthropic-ai/sandbox-runtime/dist/index.js'
import { prepare } from '../../.build/srt-host/sandbox.mjs'

const root = process.env.HOME
const project = join(root, 'project')
const mode = process.argv[2] ?? 'short'
assert.ok(['short', 'full', 'ws'].includes(mode))
const count = mode === 'full' ? 1800 : 5
const interval = mode === 'full' ? 1000 : 100
console.log(JSON.stringify({ start: new Date(), mode, count, interval, maxDelayMs: 2000 }))
const { certPem, keyPem } = generateCa({ cn: 'localhost', validityDays: 1 })
// A local test root for the origin, trusted only by this proxy process.
setDefaultCACertificates([certPem])
let connects = 0, filtered = 0, requests = 0, upgrades = 0
let received = 0, worst = 0, schedule = 0, originOK = false
const origin = createServer({ key: keyPem, cert: certPem }, async (req, res) => {
  requests++
  let body = ''
  for await (const data of req) body += data
  originOK = req.url === '/' + mode && body === 'synthetic-payload'
  if (!originOK) return res.writeHead(403).end()
  res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' })
  schedule = performance.now()
  for (let i = 0; i < count; i++) {
    await wait(Math.max(0, schedule + interval * i - performance.now()))
    if (res.destroyed) return
    res.write(i + '\n')
  }
  await wait(Math.max(0, schedule + interval * count - performance.now()))
  res.end()
})
origin.on('upgrade', (_, socket) => { upgrades++; socket.destroy() })
origin.listen(0, '127.0.0.1')
await once(origin, 'listening')
const { port } = origin.address()
const paths = { project, home: join(root, 'home'), account: root, guard: realpathSync('.build'),
  executable: realpathSync(process.execPath) }
copyFileSync(join(import.meta.dirname, 'stream-client.mjs'), join(project, 'client.mjs'))
let sandbox, child
try {
  sandbox = await prepare(paths, ['client.mjs', String(port), mode], async target => {
    connects++
    return target.host === 'localhost' && target.port === port
  }, async (request, info) => {
    filtered++
    const ok = info?.scheme === 'https' && info.target?.port === port &&
      info.target.host === 'localhost' && request.headers.get('x-proof-account') === 'fake-account' &&
      await request.text() === 'synthetic-payload'
    return { action: ok ? 'allow' : 'deny' }
  })
  const files = readdirSync(process.env.TMPDIR, { recursive: true, withFileTypes: true })
    .filter(entry => entry.isFile())
  assert.ok(files.some(entry => entry.name === 'trust-bundle.crt'))
  for (const entry of files) {
    assert.ok(!entry.name.endsWith('.key'))
    assert.ok(!readFileSync(join(entry.parentPath, entry.name)).includes('PRIVATE KEY'))
  }
  child = sandbox.start()
  child.stdin.end()
  const closed = once(child, 'close')
  const deadline = setTimeout(() => child.kill('SIGKILL'), count * interval + 15000)
  deadline.unref()
  let failure = ''
  child.stderr.on('data', chunk => {
    const safe = chunk.toString().match(/Request stopped ([A-Za-z0-9_]+)|Unexpected response status (\d+)/)
    if (safe) failure = safe[0]
  })
  for await (const line of createInterface({ input: child.stdout })) {
    if (mode === 'ws') {
      assert.match(line, /^upgrade-reply [45]\d\d$/)
      continue
    }
    assert.equal(line, String(received))
    const delay = performance.now() - schedule - received * interval
    assert.ok(delay >= -10 && delay <= 2000, 'Late or early record ' + received)
    worst = Math.max(worst, delay)
    if (++received % 60 === 0) console.log(JSON.stringify({ received, worstMs: worst }))
  }
  const [exit, signal] = await closed
  clearTimeout(deadline)
  console.log(JSON.stringify({ exit, signal, failure, connects, filtered, requests, upgrades,
    originOK, received, worstMs: worst, end: new Date() }))
  assert.equal(connects, 1)
  if (mode === 'ws') {
    assert.equal(signal, null)
    assert.ok(exit === 0 || failure === 'Request stopped ECONNRESET')
    assert.equal(upgrades + requests, 0)
    assert.equal(filtered, 0)
    console.log('WebSocket upgrade refused. Payload and account unknown.')
  } else {
    assert.equal(exit, 0)
    assert.equal(filtered, 1)
    assert.equal(requests, 1)
    assert.equal(originOK, true)
    assert.equal(received, count)
    console.log('HTTPS stream passed')
  }
} finally {
  if (child && child.exitCode === null && child.signalCode === null) child.kill('SIGKILL')
  await sandbox?.close()
  origin.closeAllConnections()
  origin.close()
}
