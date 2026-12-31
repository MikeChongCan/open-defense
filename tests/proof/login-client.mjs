// A stand-in for one CLI. Its only destinations are the two loopback names.
import { once } from 'node:events'
import https from 'node:https'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { createHash } from 'node:crypto'

const [name, port] = process.argv.slice(2)
const placeholder = process.env[name]
if (!placeholder?.startsWith('fake_value_')) process.exit(2)
if ([...Object.values(process.env), ...process.argv].some(v => v.includes('OD-SYNTHETIC-')))
  process.exit(3)
const proxy = new URL(process.env.HTTPS_PROXY)
if (proxy.hostname !== '127.0.0.1') process.exit(4)
// Simulate a client caching its environment variable in the fresh private home.
writeFileSync(join(process.env.HOME, 'tmp/cache'), placeholder, { flag: 'wx', mode: 0o600 })
const digest = createHash('sha256').update(placeholder).digest('hex')
console.log(digest)
await once(process.stdin, 'data')
process.stdin.pause()
const agent = new https.Agent({ proxyEnv: { HTTPS_PROXY: proxy.href, NO_PROXY: '' } })
try {
  for (const host of ['localhost', '127.0.0.1']) {
    const response = await new Promise((resolve, reject) => {
      https.get({ host, port, path: '/check', agent,
        headers: { Authorization: 'Bearer ' + placeholder } }, resolve).once('error', reject)
    })
    if (response.statusCode !== 204) process.exit(5)
    response.resume()
    await once(response, 'end')
  }
} catch (error) {
  console.error(/^[A-Z0-9_]+$/.test(error.code) ? error.code : 'request-failed')
  process.exitCode = 6
} finally {
  agent.destroy()
}
