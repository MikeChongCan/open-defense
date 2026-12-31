import { once } from 'node:events'
import { realpathSync } from 'node:fs'
import { join } from 'node:path'
import { prepare } from '../../.build/srt-host/sandbox.mjs'

const [exe, flag, store] = process.argv.slice(2)
const root = process.env.HOME
if (exe !== realpathSync('.build/keychain-proof') || flag !== '--probe' ||
    !['login', 'data-protection'].includes(store)) process.exit(12)
const sandbox = await prepare({
  project: join(root, 'project'), home: join(root, 'home'), account: root,
  executable: exe, guard: realpathSync('.build'),
}, [flag, store], async () => false, async () => ({ action: 'deny' }))
try {
  const child = sandbox.start(['inherit', 'inherit', 'ignore'])
  const timeout = setTimeout(() => child.kill('SIGKILL'), 5000)
  timeout.unref()
  const [code] = await once(child, 'exit')
  process.exitCode = [10, 11].includes(code) ? code : 12
} finally {
  await sandbox.close()
}
