import assert from 'node:assert/strict'
import { Duplex } from 'node:stream'
import test from 'node:test'
import { Control } from '../../.build/srt-host/control.ts'
import { isAnswer } from '../../.build/srt-host/wire.ts'

function pair(timeout = 500) {
  const writes = []
  const socket = new Duplex({
    read() {},
    write(data, _, done) { writes.push(JSON.parse(data)); done() },
  })
  let lost = 0
  const control = new Control(socket, () => { lost++ }, timeout)
  return { control, writes, reply: data => socket.emit('data', data), socket, losses: () => lost }
}
const answer = (seq, decision) => JSON.stringify({ v: 1, seq, decision }) + '\n'

test('wire validator rejects missing fields, extra authority and invalid sequence numbers', () => {
  const valid = { v: 1, seq: 1, decision: 'deny' }
  assert.equal(isAnswer(valid), true)
  for (const invalid of [null, [], {}, { ...valid, role: 'desktop' }, { ...valid, v: 2 },
    { ...valid, seq: -1 }, { ...valid, seq: 0.5 }, { ...valid, seq: 2 ** 53 },
    { ...valid, seq: '1' }, { ...valid, decision: true }]) assert.equal(isAnswer(invalid), false)
})

test('coalesced and fragmented replies match only their own request', async () => {
  const pair1 = pair()
  const { control, writes, reply, losses } = pair1
  const a = control.ask('connect', 'example.test', 443)
  const b = control.ask('https', 'example.test', 443)
  assert.deepEqual(writes[0], { v: 1, seq: 1, kind: 'connect', host: 'example.test', port: 443, code: 0 })
  const data = answer(2, 'allow') + answer(1, 'deny')
  reply(data.slice(0, 12))
  reply(data.slice(12))
  assert.deepEqual(await Promise.all([a, b]), [false, true])
  assert.equal(losses(), 0)
  reply(answer(2, 'allow'))
  assert.equal(losses(), 1)
  assert.equal(await control.ask('ready'), false)
})

test('a missing decision closes the session and denies all waiting requests', async () => {
  const { control, losses } = pair(30)
  assert.deepEqual(await Promise.all([control.ask('ready'), control.ask('ping')]), [false, false])
  assert.equal(losses(), 1)
})

test('malformed, duplicate-field, unsolicited and truncated answers fail closed', async () => {
  for (const data of ['null\n', '{\n', 'x'.repeat(129), answer(2, 'allow'), answer(1, 'maybe'),
    '{"v":1,"seq":1,"decision":"deny","decision":"allow"}\n', '{"v":1,']) {
    const { control, reply, losses, socket } = pair()
    const pending = control.ask('ready')
    reply(data)
    socket.emit('end')
    assert.equal(await pending, false)
    assert.equal(losses(), 1)
  }
})
