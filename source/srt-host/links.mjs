import { readdirSync, readlinkSync, realpathSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { inside, literal, present, Refused, spellings } from './names.mjs'

// Git never runs a file from these folders of a repository. They can be large.
const gitData = new Set(['objects', 'refs', 'logs', 'lfs'])
const maxHops = 40

/**
 * Deny rules for the paths that git or an agent loads. Each call to `protect`
 * keeps the whole way to a path: every link on it, a part that does not exist
 * yet, and the final target. A folder includes its contents, and each link in
 * it is followed in the same way. Paths outside the project need no rule, but
 * a link there can lead back into the project.
 */
export class Protection {
  constructor(project, deadline = Infinity) {
    this.project = project
    this.deadline = deadline
    this.rules = new Map()
    this.done = new Set()
    this.names = new Map()
  }

  checkTime() {
    if (performance.now() > this.deadline) throw new Refused('project-too-large')
  }

  // srt also denies a rename or a replacement of each parent folder of a rule.
  keep(rule) {
    this.rules.set(JSON.stringify(rule), rule)
  }

  // Seatbelt compares the name on disk. Git settings can use other letter case.
  onDisk(path) {
    let name = this.names.get(path)
    if (!name) this.names.set(path, name = realpathSync.native(path))
    return name
  }

  /** Walk one path as the kernel does. Return the final target, if it exists. */
  target(path) {
    let folder = '/'
    let hops = 0
    const parts = path.split('/').reverse()
    while (parts.length) {
      const part = parts.pop()
      if (part === '' || part === '.') continue
      if (part === '..') {
        folder = dirname(folder)
        continue
      }
      const next = join(folder, part)
      const stat = present(next)
      const own = inside(this.project, next)
      if (!stat) {
        if (own && /[*?[\]]/.test(folder)) throw new Refused('protected-path')
        if (own) for (const text of spellings(part)) this.keep(join(folder, text))
        return
      }
      if (stat.isSymbolicLink()) {
        if (++hops > maxHops) throw new Refused('protected-path')
        if (own) this.keep(literal(join(folder, this.linkName(folder, part, stat.ino))))
        const to = readlinkSync(next)
        if (to.startsWith('/')) folder = '/'
        parts.push(...to.split('/').reverse())
        continue
      }
      folder = this.onDisk(next)
      if (!stat.isDirectory() && parts.some(rest => rest !== '' && rest !== '.')) break
    }
    return folder
  }

  // realpath would follow the link, so find its name on disk in the folder.
  linkName(folder, part, inode) {
    const names = readdirSync(folder)
    const name = names.includes(part) ? part : names.find(entry => present(join(folder, entry))?.ino === inode)
    if (!name) throw new Refused('protected-path')
    return name
  }

  /**
   * `named`: a rule by name already denies the path itself and its contents.
   * `flat`: only direct entries of the folder are loaded, as for git hooks.
   */
  protect(path, { named = false, flat = false } = {}) {
    const target = this.target(path)
    if (!target) return
    const folder = present(target)?.isDirectory()
    // A rule for the project or a parent of it would close the whole project.
    const above = inside(target, this.project)
    if (above && !(flat && target !== this.project)) throw new Refused('protected-path')
    if (!above && inside(this.project, target) && !(named && target === path)) this.keep(literal(target))
    if (folder) this.contents(target, above)
  }

  contents(start, flat) {
    const folders = [start]
    while (folders.length) {
      const folder = folders.pop()
      if (this.done.has(folder)) continue
      if (!flat) this.done.add(folder)
      const entries = readdirSync(folder, { withFileTypes: true })
      this.checkTime()
      const repository = entries.some(entry => entry.name === 'HEAD')
      for (const entry of entries) {
        const path = join(folder, entry.name)
        if (entry.isSymbolicLink()) this.protect(path, { named: true })
        else if (entry.isDirectory() && !flat && !(repository && gitData.has(entry.name))) folders.push(path)
      }
    }
  }
}
