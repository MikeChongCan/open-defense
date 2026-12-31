import { lstatSync, realpathSync } from 'node:fs'
import { basename, dirname, isAbsolute, join, relative } from 'node:path'

export const literal = path => ({ path, literal: true })
export const inside = (base, child) => {
  const rel = relative(base.normalize('NFD').toLowerCase(), child.normalize('NFD').toLowerCase())
  return rel !== '..' && !rel.startsWith('../') && !isAbsolute(rel)
}
export const present = path => lstatSync(path, { throwIfNoEntry: false })

// APFS opens one file under every one of these spellings. Seatbelt compares
// the exact bytes, so a rule must name each spelling that could be created.
const folds = new Map(Object.entries({
  k: ['\u212a'], s: ['\u017f'], ss: ['\u00df', '\u1e9e'], st: ['\ufb05', '\ufb06'],
  ff: ['\ufb00'], fi: ['\ufb01'], fl: ['\ufb02'], ffi: ['\ufb03'], ffl: ['\ufb04'],
}))

/** srt globs that together match each spelling of one ASCII file name. */
export function spellings(name) {
  if (!/^[\w .@+,=~-]+$/.test(name)) throw new Error('Unsupported protected name')
  const lower = name.toLowerCase()
  const tails = [['']]
  for (let at = lower.length - 1; at >= 0; at--) {
    const char = lower[at]
    const same = /[a-z]/.test(char) ? '[' + char + char.toUpperCase() + ']' : char
    const found = tails[0].map(tail => same + tail)
    for (const [text, others] of folds)
      if (lower.startsWith(text, at))
        for (const other of others) found.push(...tails[text.length - 1].map(tail => other + tail))
    if (found.length > 128) throw new Error('Unsupported protected name')
    tails.unshift(found)
  }
  return tails[0]
}

/** Match a name at any depth below a folder, with everything beneath it. */
export const anywhere = (folder, name) => spellings(name).map(text => join(folder, '**', text))

/**
 * Deny rules that keep one path fixed, if it can be reached through `root`.
 * A link on the way is protected as well as its target. A missing part is
 * protected by name, so the agent cannot create it.
 */
export function fixed(root, path, depth = 0) {
  if (depth > 40) throw new Error('Too many links')
  if (!inside(root, path)) return []
  let folder = root
  const parts = relative(root.normalize('NFD').toLowerCase(), path.normalize('NFD').toLowerCase()) === ''
    ? [] : path.split('/').slice(root.split('/').length)
  for (const [index, part] of parts.entries()) {
    const next = join(folder, part)
    const stat = present(next)
    if (stat && !stat.isSymbolicLink()) {
      folder = realpathSync.native(next)
      continue
    }
    if (/[*?[\]]/.test(folder)) throw new Error('Unsupported protected folder')
    const rules = spellings(part).map(text => join(folder, text))
    if (!stat) return rules
    const rest = parts.slice(index + 1)
    return [...rules, ...fixed(root, join(linkTarget(next), ...rest), depth + 1)]
  }
  return [literal(folder)]
}

/** The path a link leads to. Its last part does not have to exist. */
export function linkTarget(link) {
  try { return realpathSync.native(link) } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
  throw new Error('Unsupported dangling link ' + basename(dirname(link)))
}
