import { once } from 'node:events'
import { Socket } from 'node:net'
import { Control } from './control.ts'
import { InvalidProject, prepare } from './sandbox.mjs'

// The daemon makes the helper the leader of a new group. On control loss
// stop the whole group, even if a child is blocked or ignoring signals.
function stop(): never {
  try { process.kill(-process.pid, 'SIGKILL') } finally { process.exit(1) }
}
for (const event of ['uncaughtException', 'unhandledRejection', 'SIGTERM', 'SIGHUP', 'SIGINT']) {
  process.on(event, stop)
}
process.kill(-process.pid, 0)
const daemon = new Control(new Socket({ fd: 3, readable: true, writable: true }), stop)
const [project, home, executable, guard, state] = process.argv.slice(2)
const timer = setInterval(async () => { if (!await daemon.ask('ping')) stop() }, 2000)

let code = 125
let outcome = 'exit'
try {
  const sandbox = await prepare({ project, home, executable, guard, state }, [],
    async ({ host, port }) => daemon.ask('connect', host, port),
    async (_request, info) => {
      const target = info?.target
      if (!target || !['http', 'https'].includes(info.scheme) || info.requestTargetIsAmbiguous)
        return { action: 'deny' }
      const allowed = await daemon.ask(info.scheme, target.host, target.port)
      return { action: allowed ? 'allow' : 'deny' }
    })
  try {
    await sandbox.check()
    if (!await daemon.ask('ready')) stop()
    // Descriptor 4 is the private PTY slave. Never inherit helper descriptors.
    const agent = sandbox.start([4, 4, 4])
    const ended = once(agent, 'exit')
    await once(agent, 'spawn')
    if (!await daemon.ask('started')) stop()
    const [status] = await ended
    code = status ?? 128
  } finally {
    await sandbox.close()
  }
} catch (error) {
  if (error instanceof InvalidProject) outcome = 'invalid-project'
  // Errors from srt may contain a URL, an environment value or a command.
  // Send a fixed diagnostic only. Never run the unwrapped command.
  code = 125
}
clearInterval(timer)
await daemon.ask(outcome, '', 0, code)
daemon.close(true)
process.exit(code)
