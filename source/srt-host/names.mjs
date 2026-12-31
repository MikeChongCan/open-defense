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

/** Match a name at any depth below a folder, with everything beneath it. */
export const anywhere = (folder, name) => spellings(name).map(text => join(folder, '**', text))
