// QA Mac only. A human checks the window and runs the outside control.
import { once } from 'node:events'
import { realpathSync } from 'node:fs'
import { join } from 'node:path'
import { prepare } from '../../.build/srt-host/sandbox.mjs'

const root = process.env.HOME
if (process.argv[2] !== '--qa-mac' || !/^\/private\/tmp\/od-proof\.[A-Za-z0-9]+$/.test(root)) {
  console.error('Use the disposable QA Mac procedure in tests/escape/README.md.')
  process.exit(2)
}

let sandbox, child, timer
try {
  sandbox = await prepare({
    project: join(root, 'project'), home: join(root, 'home'), account: root,
    guard: realpathSync('.build'), executable: realpathSync('/usr/bin/open'),
  }, ['-b', 'com.apple.TextEdit'], async () => false, async () => ({ action: 'deny' }))
  await sandbox.check()
  child = sandbox.start('ignore')
  timer = setTimeout(() => child.kill('SIGKILL'), 10000)
  const [status, signal] = await once(child, 'exit')
  if (signal || status === 125 || status === 126 || status === 127) throw new Error()
  if (status === 0) {
    console.error('The application launch request succeeded. Treat this as a failure.')
    process.exitCode = 1
  } else {
    console.log('Launch returned ' + status + '. Check that TextEdit stayed closed and repeat the control.')
  }
} catch {
  console.error('Incomplete launch test. Keep the result unknown.')
  process.exitCode = 2
} finally {
  clearTimeout(timer)
  if (child && child.exitCode === null && child.signalCode === null) child.kill('SIGKILL')
  await sandbox?.close()
}
