import assert from 'node:assert/strict'
import test from 'node:test'
import { projectRules } from '../../.build/test/srt-host/git.mjs'
import { claudeFolder, pathFilters } from '../../.build/test/srt-host/names.mjs'
import { extendProfile } from '../../.build/test/srt-host/sandbox.mjs'

const paths = { project: '/project', home: '/home', terminal: '/dev/ttys012' }
const none = { places: [], pins: [] }
const wrap = folder => "env A=b /usr/bin/sandbox-exec -p '(version 1)\n(deny default (with message \"tag\"))\n" +
  '(allow process-exec)\n(allow file-ioctl (literal "/dev/tty"))\n(allow file-write*\n  (subpath "' + folder +
  "\"))' /bin/sh -c 'exec true'"
const wrapped = wrap('/project')
const heads = '(require-any (regex "^/project/(.*/)?[hH][eE][aA][dD]$") (regex "^/home/(.*/)?[hH][eE][aA][dD]$"))'

test('the profile gains the folder clone and HEAD rules, and control of one device', () => {
  const added = '"))\n(deny file-clone (vnode-type DIRECTORY))\n' +
    '(deny file-write* file-write-create file-write-unlink (regex ' + JSON.stringify(claudeFolder('/project')) + '))\n' +
    '(deny file-write-create ' + heads + ')\n' +
    '(deny file-write* (require-all ' + heads + ' (require-not (vnode-type DIRECTORY))))'
  const [before, after] = wrapped.split('"))\' /bin')
  assert.equal(extendProfile(wrapped, { ...paths, terminal: undefined }, none), before + added + "' /bin" + after)
  assert.equal(extendProfile(wrapped, paths, none),
    before + added + '\n(allow file-ioctl (literal "/dev/ttys012"))\' /bin' + after)
})

test('only the checkouts in a .claude folder are open', () => {
  const rule = new RegExp(claudeFolder('/a.b'))
  for (const path of ['.claude', '.CLAUDE/x', 'x/.claude/settings.json', '.claude/worktrees', '.claude/Worktrees',
    '.claude/w', '.claude/work/x', '.claude/worktree', '.claude/worktrees2/x', '.claude/worktree\u017f/x', '.claude/xworktrees/y',
    '.claude/worktrees/w/.claude', '.claude/worktrees/w/a/.claude/x', '.claude/worktrees/.claude/x'])
    assert.ok(rule.test('/a.b/' + path), path)
  for (const path of ['.claude/worktrees/w', '.claude/worktrees/w/src/x', '.claudex', 'claude/x', '.claude2/x'])
    assert.ok(!rule.test('/a.b/' + path), path)
  assert.ok(!rule.test('/aXb/.claude'))
})

test('a folder name is never read as a rule', () => {
  for (const project of ['/my-file-clone', '/x (allow pseudo-tty)', '/a\\"b (allow file-clone)', `/it'"'"'s`])
    assert.ok(extendProfile(wrap(project), paths, none).includes('(deny file-clone (vnode-type DIRECTORY))'))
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
    assert.throws(() => extendProfile(change(wrapped), paths, none), /Unexpected sandbox profile/)
  }
  for (const terminal of ['/dev/tty', '/dev/ttys', '/dev/ttys01', '/dev/ttys012")) (allow default', '/dev/ptmx', '/dev/disk0'])
    assert.throws(() => extendProfile(wrapped, { ...paths, terminal }, none), /Unexpected sandbox profile/)
})

test('a path that looks like the end of the profile has its own reason', () => {
  // srt writes a single quote as '"'"'. The text after it then looks like the end.
  for (const part of ["x'\"'\"' /bin/sh -c y", "x' /usr/bin/sandbox-exec -p '\"'\"'(version 1)"])
    assert.throws(() => extendProfile(wrap('/' + part), { ...paths, project: '/' + part.replaceAll(`'"'"'`, "'") }, none),
      { outcome: 'unsupported-path' })
})

test('a scan that takes too long has its own reason', async () => {
  await assert.rejects(projectRules(import.meta.dirname, '/var/empty', ['CLAUDE.md'], {}, -1),
    { outcome: 'project-too-large' })
})

test('places on disk become grouped filters, and an unusual name stops the start', () => {
  const places = Array.from({ length: 100 }, (_, i) => '/project/a.b (' + i + ')/file')
  const text = pathFilters('/project', places, '(/.*)?')
  const filters = [...text.matchAll(/\(regex ("(?:\\.|[^"\\])*")\)/g)].map(match => new RegExp(JSON.parse(match[1])))
  assert.ok(filters.length < 12)
  const denied = path => filters.some(filter => filter.test(path))
  for (const place of places) assert.ok(denied(place) && denied(place + '/x') && !denied(place + 'x'))
  assert.ok(!denied('/project/aXb (1)/file') && !denied('/project/a.b (1)') && !denied('/project/a.b (100)/file'))
  assert.throws(() => pathFilters('/project', ['/project/a\nb'], ''), { outcome: 'protected-path' })
  assert.throws(() => pathFilters('/project', ['/project/' + 'a'.repeat(1000)], ''), { outcome: 'protected-path' })
})
