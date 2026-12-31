import { lstatSync } from 'node:fs'
import { isAbsolute, join, relative } from 'node:path'

export const literal = path => ({ path, literal: true })
export const inside = (base, child) => {
  const rel = relative(base.normalize('NFD').toLowerCase(), child.normalize('NFD').toLowerCase())
  return rel !== '..' && !rel.startsWith('../') && !isAbsolute(rel)
}
export const present = path => lstatSync(path, { throwIfNoEntry: false })

/** The project cannot start contained. The daemon shows a fixed text for the outcome. */
export class Refused extends Error {
  constructor(outcome) { super(outcome); this.outcome = outcome }
}

/**
 * Do the work for each item from `take`, at most 32 at a time. The work can add
 * items. Most of the time is spent in the kernel, so a slow item stops no other.
 */
export function pool(take, work) {
  return new Promise((resolve, reject) => {
    let active = 0
    function next() {
      for (let item; active < 32 && (item = take()) !== undefined;) {
        active++
        work(item).then(() => { active--; next() }).catch(reject)
      }
      if (!active) resolve()
    }
    next()
  })
}

// APFS opens one file under every one of these spellings. Seatbelt compares
// the exact bytes, so a rule must name each spelling that could be created.
const folds = new Map(Object.entries({
  k: ['\u212a'], s: ['\u017f'], ss: ['\u00df', '\u1e9e'], st: ['\ufb05', '\ufb06'],
  ff: ['\ufb00'], fi: ['\ufb01'], fl: ['\ufb02'], ffi: ['\ufb03'], ffl: ['\ufb04'],
}))

/** srt globs that together match each spelling of one ASCII file name. */
export function spellings(name) {
  if (!/^[ -~]+$/.test(name) || /[*?[\]]/.test(name)) throw new Refused('protected-path')
  const lower = name.toLowerCase()
  const tails = [['']]
  for (let at = lower.length - 1; at >= 0; at--) {
    const char = lower[at]
    const same = /[a-z]/.test(char) ? '[' + char + char.toUpperCase() + ']' : char
    const found = tails[0].map(tail => same + tail)
    for (const [text, others] of folds)
      if (lower.startsWith(text, at))
        for (const other of others) found.push(...tails[text.length - 1].map(tail => other + tail))
    if (found.length > 128) throw new Refused('protected-path')
    tails.unshift(found)
  }
  return tails[0]
}

/**
 * Claude Code keeps full checkouts in .claude/worktrees. They are project files,
 * not agent settings. The protected names inside each checkout stay protected.
 */
export const workspace = path => /\/\.claude\/worktrees$/i.test(path)

/** True if a rule by name already denies this path and each new file with its name. */
export function namedRule(root, path, names) {
  const parts = path.slice(root.length + 1).toLowerCase().split('/')
  return parts.some((part, at) => names.has(part) &&
    !(part === '.claude' && parts[at + 1] === 'worktrees' && at + 2 < parts.length))
}

const exact = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const anyCase = text => [...text].map(char => /[a-z]/i.test(char)
  ? '[' + char.toLowerCase() + char.toUpperCase() + ']' : exact(char)).join('')

export const below = folder => '^' + exact(folder) + '/(.*/)?'

/**
 * Profile filters for many paths below a folder. A path filter for each one
 * makes sandbox-exec very slow. A string in a profile has at most 1,025 bytes.
 */
export function pathFilters(root, paths, tail) {
  const groups = []
  let size = Infinity
  for (const path of paths) {
    if (/[\0-\x1f]/.test(path)) throw new Refused('protected-path')
    const name = exact(path.slice(root.length + 1))
    const length = Buffer.byteLength(JSON.stringify(name))
    if (size + length > 600) {
      groups.push([])
      size = 0
    }
    groups.at(-1).push(name)
    size += length
  }
  return groups.map(names => {
    const text = JSON.stringify('^' + exact(root) + '/(' + names.join('|') + ')' + tail + '$')
    if (Buffer.byteLength(text) > 1000) throw new Refused('protected-path')
    return '(regex ' + text + ')'
  }).join(' ')
}

/**
 * A regular expression for each .claude folder and its contents, except the
 * checkouts in its worktrees folder. That folder itself cannot be replaced.
 * srt has no pattern for "any name except this one".
 */
export function claudeFolder(project) {
  const name = 'worktrees'
  const others = [...name].flatMap((char, at) => [
    ...(at ? [anyCase(name.slice(0, at))] : []),
    anyCase(name.slice(0, at)) + '[^/' + char + char.toUpperCase() + '][^/]*',
  ])
  others.push(anyCase(name) + '[^/]+')
  return below(project) + anyCase('.claude') + '(/((' + others.join('|') + ')(/.*)?|' + anyCase(name) + '))?$'
}

/** Match a name at any depth below a folder, with everything beneath it. */
export const anywhere = (folder, name) => spellings(name).map(text => join(folder, '**', text))
