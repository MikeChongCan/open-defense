import { Socket } from 'node:net'
import { isAnswer, type Question } from './wire.ts'

type Pending = { resolve: (allowed: boolean) => void, timer: NodeJS.Timeout }

// One inherited stream per session. A stale answer cannot allow a different request.
export class Control {
  private channel: Socket
  private pending = new Map<number, Pending>()
  private sequence = 0
  private partial = ''
  private stopped = false
  private lost: () => void
  private timeout: number

  constructor(channel: Socket, lost: () => void, timeout = 3000) {
    this.channel = channel
    this.lost = lost
    this.timeout = timeout
    channel.setEncoding('utf8')
    channel.on('data', data => this.receive(String(data)))
    channel.on('end', () => this.close())
    channel.on('error', () => this.close())
    channel.on('close', () => this.close())
  }

  ask(kind: string, host = '', port = 0, code = 0): Promise<boolean> {
    if (this.stopped || this.pending.size >= 32 || !Number.isSafeInteger(this.sequence + 1)) {
      this.close()
      return Promise.resolve(false)
    }
    const seq = ++this.sequence
    const question: Question = { v: 1, seq, kind, host, port, code }
    return new Promise(resolve => {
      const timer = setTimeout(() => this.close(), this.timeout)
      this.pending.set(seq, { resolve, timer })
      this.channel.write(JSON.stringify(question) + '\n')
    })
  }

  private receive(data: string) {
    this.partial += data
    while (!this.stopped) {
      const end = this.partial.indexOf('\n')
      if (end > 128 || (end === -1 && this.partial.length > 128)) return this.close()
      if (end === -1) return
      const line = this.partial.slice(0, end)
      this.partial = this.partial.slice(end + 1)
      let reply: unknown
      try { reply = JSON.parse(line) } catch { return this.close() }
      if (!isAnswer(reply) || JSON.stringify(reply) !== line ||
          !['allow', 'deny'].includes(reply.decision)) return this.close()
      const pending = this.pending.get(reply.seq)
      if (!pending) return this.close()
      clearTimeout(pending.timer)
      this.pending.delete(reply.seq)
      pending.resolve(reply.decision === 'allow')
    }
  }

  close(finished = false) {
    if (this.stopped) return
    this.stopped = true
    this.channel.destroy()
    for (const { resolve, timer } of this.pending.values()) {
      clearTimeout(timer)
      resolve(false)
    }
    this.pending.clear()
    if (!finished) this.lost()
  }
}
