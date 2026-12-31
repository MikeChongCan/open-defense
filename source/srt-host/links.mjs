import { readdirSync, readlinkSync, realpathSync } from 'node:fs'
import { lstat, readdir } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { inside, namedRule, present, Refused, spellings, workspace } from './names.mjs'

// Git never runs a file from these folders of a repository. They can be large.
const gitData = new Set(['objects', 'refs', 'logs', 'lfs'])
const maxHops = 40
const parallel = 32
// The profile has a size limit, and a large one starts slowly.
const maxPlaces = 2000
const maxMissing = 100
const crowd = 16

/**
 * Deny rules for the paths that git or an agent loads. Each call to `protect`
 * keeps the whole way to a path: every link on it, a part that does not exist
 * yet, and the final target. A folder includes its contents, and each link in
 * it is followed in the same way. Paths outside the project need no rule, but
 * a link there can lead back into the project.
 */
export class Protection {
  constructor(project, names, deadline = Infinity) {
    this.project = project
    this.protectedNames = names
    this.deadline = deadline
    this.places = new Set()
    this.missing = new Set()
    this.done = new Set()
    this.names = new Map()
    this.skipped = new Set()
    this.shared = new Map()
  }

  checkTime() {
    if (performance.now() > this.deadline) throw new Refused('project-too-large')
  }

  /** Deny one place in the project. A rule by name can already cover it. */
  keep(path) {
    if (!namedRule(this.project, path, this.protectedNames)) this.places.add(path)
  }

  /**
   * The final rules: `places` on disk, and srt patterns for names that do not
   * exist yet. A folder replaces the places below it. If there are too many,
   * close the deepest folders that hold many of them.
   */
  finish() {
    const { places, project } = this
    const parents = path => {
      const found = []
      for (let folder = dirname(path); folder.length > project.length; folder = dirname(folder)) found.push(folder)
      return found
    }
    for (const path of places) if (parents(path).some(folder => places.has(folder))) places.delete(path)
    while (places.size > maxPlaces) {
      const counts = new Map()
      for (const path of places) for (const folder of parents(path)) counts.set(folder, (counts.get(folder) ?? 0) + 1)
      const crowded = [...counts].filter(([, count]) => count >= crowd).map(([folder]) => folder)
      if (!crowded.length) throw new Refused('too-many-links')
      const folder = crowded.reduce((a, b) => b.split('/').length > a.split('/').length ? b : a)
      for (const path of places) if (path.startsWith(folder + '/')) places.delete(path)
      places.add(folder)
    }
    if (this.missing.size > maxMissing) throw new Refused('too-many-links')
    return { places: [...places], missing: [...this.missing], pins: [...new Set([...places].flatMap(parents))] }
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
    let entered = false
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
      entered ||= own
      if (!stat) {
        if (own && /[*?[\]]/.test(folder)) throw new Refused('protected-path')
        if (own && !namedRule(this.project, next, this.protectedNames))
          for (const text of spellings(part)) this.missing.add(join(folder, text))
        return
      }
      if (stat.isSymbolicLink()) {
        if (++hops > maxHops) {
          // The agent cannot repair or change a loop that is outside the project.
          if (!entered) return
          throw new Refused('protected-path')
        }
        if (own) this.keep(join(folder, this.linkName(folder, part, stat.ino)))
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
  async protect(path, { named = false, flat = false } = {}) {
    const target = this.target(path)
    if (!target) return
    const stat = present(target)
    // A rule for the project or a parent of it would close the whole project.
    const above = inside(target, this.project)
    if (above && !(flat && target !== this.project)) throw new Refused('protected-path')
    if (!above && inside(this.project, target) && !(named && target === path)) this.keep(target)
    if (stat?.isDirectory()) await this.contents(target, above)
    else if (stat) this.file(target, stat)
  }

  // Another name of the same file can be in an open folder.
  file(path, stat) {
    if (stat.isFile() && stat.nlink > 1) this.shared.set(stat.dev + ':' + stat.ino, path)
  }

  async contents(start, flat) {
    const folders = [start]
    while (folders.length) {
      this.checkTime()
      const batch = folders.splice(0, parallel).filter(folder => !this.done.has(folder) && !this.skipped.has(folder))
      if (!flat) for (const folder of batch) this.done.add(folder)
      const lists = await Promise.all(batch.map(folder => readdir(folder, { withFileTypes: true })))
      for (const [index, folder] of batch.entries()) {
        const repository = lists[index].some(entry => entry.name === 'HEAD')
        const files = []
        for (const entry of lists[index]) {
          const path = join(folder, entry.name)
          if (workspace(path)) continue
          if (entry.isSymbolicLink()) await this.protect(path, { named: true })
          else if (entry.isFile()) files.push(path)
          else if (entry.isDirectory() && !flat && !(repository && gitData.has(entry.name))) folders.push(path)
        }
        for (const path of files) this.file(path, await lstat(path))
      }
    }
  }

  /** Protect the other names in the project of each protected file. */
  async hardLinks(lists) {
    if (!this.shared.size) return
    const next = lists.values()
    await Promise.all(Array.from({ length: parallel }, async () => {
      for (const { folder, names } of next) {
        this.checkTime()
        for (const name of names) {
          const path = join(folder, name)
          const stat = await lstat(path)
          if (stat.nlink > 1 && this.shared.has(stat.dev + ':' + stat.ino)) this.keep(path)
        }
      }
    }))
  }
}
