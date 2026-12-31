import assert from 'node:assert/strict'
import test from 'node:test'
import { projectRules } from '../../.build/srt-host/git.mjs'
import { extendProfile } from '../../.build/srt-host/sandbox.mjs'

const paths = { project: '/project', home: '/home', terminal: '/dev/ttys012' }
const wrap = folder => "env A=b /usr/bin/sandbox-exec -p '(version 1)\n(deny default (with message \"tag\"))\n" +
  '(allow process-exec)\n(allow file-ioctl (literal "/dev/tty"))\n(allow file-write*\n  (subpath "' + folder +
  "\"))' /bin/sh -c 'exec true'"
const wrapped = wrap('/project')
const heads = '(require-any (regex "^/project/(.*/)?[hH][eE][aA][dD]$") (regex "^/home/(.*/)?[hH][eE][aA][dD]$"))'

test('the profile gains the folder clone and HEAD rules, and control of one device', () => {
  const added = '"))\n(deny file-clone (vnode-type DIRECTORY))\n(deny file-write-create ' + heads + ')\n' +
    '(deny file-write* (require-all ' + heads + ' (require-not (vnode-type DIRECTORY))))'
  const [before, after] = wrapped.split('"))\' /bin')
  assert.equal(extendProfile(wrapped, { ...paths, terminal: undefined }), before + added + "' /bin" + after)
  assert.equal(extendProfile(wrapped, paths),
    before + added + '\n(allow file-ioctl (literal "/dev/ttys012"))\' /bin' + after)
})

test('a folder name is never read as a rule', () => {
  for (const project of ['/my-file-clone', '/x (allow pseudo-tty)', '/a\\"b (allow file-clone)', `/it'"'"'s`])
    assert.ok(extendProfile(wrap(project), paths).includes('(deny file-clone (vnode-type DIRECTORY))'))
})

test('any other profile form or device stops the start', () => {
  const changes = [
    text => text.replace('(version 1)', '(version 2)'),
    text => text.replace('(deny default', '(allow default'),
    text => text.replace('/usr/bin/sandbox-exec', 'sandbox-exec'),
    text => text.replace('(allow file-ioctl (literal "/dev/tty"))', ''),
    text => text.replace('/bin/sh -c', '/bin/zsh -c'),
    text => text.replace('(allow process-exec)', '(allow pseudo-tty)'),
    text => text.replace('(allow process-exec)', '(allow file-clone)'),
    text => text.replace('(allow process-exec)', '(allow file-ioctl (regex #"^/dev/ttys"))'),
    text => text.replace('(allow process-exec)', '(allow file-read* (literal "/dev/ptmx"))'),
    text => text + text,
  ]
  for (const change of changes) {
    assert.notEqual(change(wrapped), wrapped)
    assert.throws(() => extendProfile(change(wrapped), paths), /Unexpected sandbox profile/)
  }
  for (const terminal of ['/dev/tty', '/dev/ttys', '/dev/ttys01', '/dev/ttys012")) (allow default', '/dev/ptmx', '/dev/disk0'])
    assert.throws(() => extendProfile(wrapped, { ...paths, terminal }), /Unexpected sandbox profile/)
})

test('a scan that takes too long has its own reason', async () => {
  await assert.rejects(projectRules(import.meta.dirname, '/var/empty', ['CLAUDE.md'], -1),
    { outcome: 'project-too-large' })
})
