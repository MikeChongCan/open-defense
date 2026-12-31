import assert from 'node:assert/strict'
import test from 'node:test'
import { extendProfile } from '../../.build/srt-host/sandbox.mjs'

const wrapped = "env A=b /usr/bin/sandbox-exec -p '(version 1)\n(deny default (with message \"tag\"))\n" +
  '(allow file-ioctl (literal "/dev/tty"))\n(allow file-write*\n  (subpath "/project"))\' /bin/sh -c \'exec true\''

test('the profile gains one folder rule and terminal control for one device', () => {
  assert.equal(extendProfile(wrapped, '/dev/ttys012'), wrapped.replace("/project\"))'",
    '/project"))\n(deny file-clone (vnode-type DIRECTORY))\n(allow file-ioctl (literal "/dev/ttys012"))\''))
  assert.ok(!extendProfile(wrapped).includes('/dev/ttys'))
})

test('any other profile form or device stops the start', () => {
  const changes = [
    text => text.replace('(version 1)', '(version 2)'),
    text => text.replace('(deny default', '(allow default'),
    text => text.replace('/usr/bin/sandbox-exec', 'sandbox-exec'),
    text => text.replace('(allow file-ioctl (literal "/dev/tty"))', ''),
    text => text.replace('/bin/sh -c', '/bin/zsh -c'),
    text => text.replace('(allow file-write*', '(allow pseudo-tty)\n(allow file-write*'),
    text => text.replace('(allow file-write*', '(allow file-ioctl (regex #"^/dev/ttys"))\n(allow file-write*'),
    text => text + text,
  ]
  for (const change of changes) {
    assert.notEqual(change(wrapped), wrapped)
    assert.throws(() => extendProfile(change(wrapped), '/dev/ttys012'), /Unexpected sandbox profile/)
  }
  for (const device of ['/dev/tty', '/dev/ttys', '/dev/ttys01', '/dev/ttys012")) (allow default', '/dev/ptmx', '/dev/disk0'])
    assert.throws(() => extendProfile(wrapped, device), /Unexpected sandbox profile/)
})
