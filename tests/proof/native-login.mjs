// Owner-only transport check. The origin always returns 401. A match proves
// use of a placeholder in a request, never acceptance by a real provider.
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { realpathSync } from 'node:fs'
import { createServer } from 'node:https'
import { join } from 'node:path'
import { setDefaultCACertificates } from 'node:tls'
import { generateCa } from '../../.build/srt-host/node_modules/@anthropic-ai/sandbox-runtime/dist/index.js'
import { prepare } from '../../.build/srt-host/sandbox.mjs'
import { candidates } from './login-cases.mjs'

const root = process.env.HOME
const [candidate, binary] = process.argv.slice(2)
const name = candidates.get(candidate)
if (!name || !binary || !/^\/private\/tmp\/od-proof\.[A-Za-z0-9]+$/.test(root)) process.exit(2)
const claude = candidate === 'claude'
const endpoint = claude ? '/v1/messages' : '/v1/responses'
const marker = 'OD-SYNTHETIC-' + randomBytes(24).toString('hex')
const { certPem, keyPem } = generateCa({ cn: 'localhost', validityDays: 1 })
setDefaultCACertificates([certPem])
let matched = false, filtered = false, timedOut = false
const origin = createServer({ key: keyPem, cert: certPem }, (req, res) => {
  if (req.method === 'POST' && req.url.split('?')[0] === endpoint &&
      req.headers.authorization === 'Bearer ' + marker) matched = true
  req.resume()
  res.writeHead(401, { 'Content-Type': 'application/json' })
  res.end('{"error":{"type":"authentication_error","message":"Synthetic test response"}}')
})
origin.listen(0, '127.0.0.1')
await once(origin, 'listening')
const { port } = origin.address()
const local = target => target?.host === 'localhost' && target.port === port
const args = claude
  ? ['-p', '--no-session-persistence', '--tools', '', 'Reply with OD-PROOF.']
  : ['exec', '--ephemeral', '--skip-git-repo-check', '-c', 'cli_auth_credentials_store="file"',
    '-c', 'openai_base_url="https://localhost:' + port + '/v1"', 'Reply with OD-PROOF.']
let sandbox, child, timeout
function stop() {
  if (!child?.pid) return
  try { process.kill(-child.pid, 'SIGKILL') } catch (err) {
    if (err.code !== 'ESRCH') throw err
  }
}
try {
  process.env[name] = marker
  const paths = { project: join(root, 'project'), home: join(root, 'home'), account: root,
    executable: realpathSync(binary), guard: realpathSync('.build') }
  sandbox = await prepare(paths, args, async target => local(target), async (request, info) => {
    const ok = local(info?.target) && info.scheme === 'https' && request.method === 'POST' &&
      new URL(request.url).pathname === endpoint
    if (ok) filtered = true
    return { action: ok ? 'allow' : 'deny' }
  }, { name, host: 'localhost', port })
  await sandbox.check()
  delete process.env[name]
  child = sandbox.start('ignore')
  timeout = setTimeout(() => { timedOut = true; stop() }, 30000)
  await once(child, 'exit')
} catch {
  // No client output, headers, paths, prompts or request bodies in diagnostics.
  process.exitCode = 2
} finally {
  delete process.env[name]
  clearTimeout(timeout)
  stop()
  await sandbox?.close()
  origin.closeAllConnections()
  origin.close()
}
const used = matched && filtered && !timedOut && !process.exitCode
console.log(name + (used ? ' sent the masked test value to the local service.' : ' transport unknown.'))
if (!used) process.exitCode = 2
