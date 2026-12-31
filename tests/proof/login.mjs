// All data comes from this test. No real agent, Keychain or vendor API.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash, randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { copyFileSync, readFileSync, readdirSync, realpathSync } from 'node:fs'
import { createServer } from 'node:https'
import { join } from 'node:path'
import { setDefaultCACertificates } from 'node:tls'
import { generateCa } from '../../.build/srt-host/node_modules/@anthropic-ai/sandbox-runtime/dist/index.js'
import { mintLeafCert } from '../../.build/srt-host/node_modules/@anthropic-ai/sandbox-runtime/dist/sandbox/mitm-leaf.js'
import { prepare } from '../../.build/srt-host/sandbox.mjs'

const root = process.env.HOME
assert.match(root, /^\/private\/tmp\/od-proof\.[A-Za-z0-9]+$/)
const project = join(root, 'project')
const agent = process.argv[2]
assert.ok(['claude', 'codex'].includes(agent))
const name = agent === 'claude' ? 'CLAUDE_CODE_OAUTH_TOKEN' : 'OPENAI_API_KEY'
const marker = 'OD-SYNTHETIC-' + randomBytes(24).toString('hex')
const paths = { project, home: join(root, 'home'), guard: realpathSync('.build'),
  executable: realpathSync(process.execPath) }
copyFileSync(join(import.meta.dirname, 'login-client.mjs'), join(project, 'client.mjs'))

// One port and one CA. A certificate for each name lets both TLS controls
// complete. Only the proxy in this process trusts the test origin CA.
const ca = { ...generateCa({ validityDays: 1 }), leafCerts: new Map() }
setDefaultCACertificates([ca.certPem])
function identity(host) {
  const { certPem, keyPem } = mintLeafCert(ca, host)
  return { cert: certPem, key: keyPem }
}
const received = []
let digest
const origin = createServer(identity('127.0.0.1'), (request, response) => {
  const value = request.headers.authorization?.replace(/^Bearer /, '') ?? ''
  const host = request.headers.host?.split(':')[0]
  received.push({
    host,
    restored: value === marker,
    placeholder: createHash('sha256').update(value).digest('hex') === digest,
    containsMarker: JSON.stringify(request.rawHeaders).includes(marker),
  })
  response.writeHead(204).end()
})
origin.addContext('localhost', identity('localhost'))
origin.listen(0, '127.0.0.1')
await once(origin, 'listening')
const { port } = origin.address()
const permits = target => target?.port === port && ['localhost', '127.0.0.1'].includes(target.host)
let sandbox, child, timer, output = '', errors = '', filters = 0
try {
  process.env[name] = marker
  sandbox = await prepare(paths, ['client.mjs', name, String(port)], async target => permits(target),
    async (_, info) => {
      const ok = info?.scheme === 'https' && permits(info.target)
      if (ok) filters++
      return { action: ok ? 'allow' : 'deny' }
    }, { name, host: 'localhost' })
  await sandbox.check()
  delete process.env[name]
  child = sandbox.start()
  timer = setTimeout(() => child.kill('SIGKILL'), 12000)
  const closed = once(child, 'close')
  child.stdout.on('data', data => { output += data })
  child.stderr.on('data', data => { errors += data })
  await Promise.race([once(child.stdout, 'data'), closed])
  assert.ok(/^[0-9a-f]{64}\n$/.test(output), 'Sandbox did not confirm the placeholder')
  digest = output.trim()
  // Inspect only this waiting fixture's argv. Do not enumerate other processes.
  const listing = execFileSync('/bin/ps', ['-ww', '-p', String(child.pid), '-o', 'command='])
  assert.ok(listing.includes('client.mjs') && !listing.includes(marker), 'Process listing check failed')
  child.stdin.end('go\n')
  const [exit, signal] = await closed
  assert.ok(!(output + errors).includes(marker), 'Marker in output')
  assert.ok(exit === 0 && !signal, 'Fixture failed ' + exit + ' ' +
    (/^[A-Z0-9_]+\n$/.test(errors) ? errors.trim() : ''))
  const files = readdirSync(root, { recursive: true, withFileTypes: true }).filter(e => e.isFile())
  assert.ok(files.some(file => file.name === 'cache'))
  for (const file of files) {
    const data = readFileSync(join(file.parentPath, file.name))
    assert.ok(!data.includes(marker), 'Marker in fixture file')
  }
  assert.equal(filters, 2)
  assert.deepEqual(received, [
    { host: 'localhost', restored: true, placeholder: false, containsMarker: true },
    { host: '127.0.0.1', restored: false, placeholder: true, containsMarker: false },
  ])
  console.log(JSON.stringify({ agent, filters, files: files.length, received, markerLeaks: 0 }))
} finally {
  delete process.env[name]
  clearTimeout(timer)
  if (child && child.exitCode === null && child.signalCode === null) child.kill('SIGKILL')
  await sandbox?.close()
  origin.closeAllConnections()
  origin.close()
}
