import { readdirSync, readlinkSync, realpathSync } from 'node:fs'
import { lstat, readdir } from 'node:fs/promises'
import { basename, dirname, join } from 'node:path'
import { setImmediate } from 'node:timers/promises'
import { inside, namedRule, pool, present, Refused, spellings, workspace } from './names.mjs'

// Git never runs a file from these folders of a repository. They can be large.
const gitData = new Set(['objects', 'refs', 'logs', 'lfs'])
const maxHops = 40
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
    this.skipped = new Set()
    this.folders = new Map()
    this.lists = new Map()
    this.waiting = []
    this.loaded = []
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

  /** An entry with exactly this name, if the folder was already read. */
  entry(folder, name) {
    let list = this.lists.get(folder)
    if (Array.isArray(list)) this.lists.set(folder, list = new Map(list.map(entry => [entry.name, entry])))
    return list?.get(name)
  }

  isOwn(path) {
    return inside(this.project, path)
  }

  /**
   * Walk one path as the kernel does. Return the final target, if it exists.
   * `start` is a folder with its name on disk, and `name` is an entry from its
   * list. Folders and lists are kept, because thousands of links share them.
   */
  target(path, start, name) {
    let folder = start ?? '/'
    let hops = 0
    let entered = start !== undefined && this.isOwn(start)
    const parts = start === undefined ? path.split('/').reverse() : [name]
    while (parts.length) {
      const part = parts.pop()
      if (part === '' || part === '.') continue
      if (part === '..') {
        folder = dirname(folder)
        continue
      }
      const next = join(folder, part)
      const known = this.folders.get(next)
      if (known) {
        entered ||= known.own
        folder = known.name
        continue
      }
      const stat = this.entry(folder, part) ?? present(next)
      const own = this.isOwn(next)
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
        if (own) this.keep(join(folder, this.linkName(folder, part)))
        const to = readlinkSync(next)
        if (to.startsWith('/')) folder = '/'
        parts.push(...to.split('/').reverse())
        continue
      }
      // Seatbelt compares the name on disk. Git settings can use other letter case.
      folder = this.entry(folder, part) ? next : realpathSync.native(next)
      if (stat.isDirectory()) this.folders.set(next, { name: folder, own })
      else if (parts.some(rest => rest !== '' && rest !== '.')) break
    }
    return folder
  }

  // realpath would follow the link, so find its name on disk in the folder.
  linkName(folder, part) {
    if (!this.lists.has(folder)) this.lists.set(folder, readdirSync(folder, { withFileTypes: true }))
    if (this.entry(folder, part)) return part
    const { ino } = present(join(folder, part))
    for (const name of this.lists.get(folder).keys()) if (present(join(folder, name))?.ino === ino) return name
    throw new Refused('protected-path')
  }

  /**
   * `named`: a rule by name already denies the path itself and its contents.
   * `flat`: only direct entries of the folder are loaded, as for git hooks.
   * Call `drain` after the last path. It reads the folders found here.
   */
  protect(path, { named = false, flat = false, start, name } = {}) {
    const target = this.target(path, start, name)
    if (!target) return
    // A rule for the project or a parent of it would close the whole project.
    const above = inside(target, this.project)
    if (above && !(flat && target !== this.project)) throw new Refused('protected-path')
    if (!above && this.isOwn(target) && !(named && target === path)) this.keep(target)
    if (this.folders.has(target) || present(target)?.isDirectory()) this.add(target, above)
    else this.loaded.push({ folder: dirname(target), names: [basename(target)] })
  }

  add(folder, flat) {
    const key = flat ? folder + '/' : folder
    if (this.done.has(key) || this.skipped.has(folder)) return
    this.done.add(key)
    this.waiting.push({ folder, flat })
  }

  /** Read each waiting folder, and follow the links in it. */
  drain() {
    return pool(() => this.waiting.pop(), async ({ folder, flat }) => {
      this.checkTime()
      let entries = this.lists.get(folder)
      try { entries ??= await readdir(folder, { withFileTypes: true }) } catch (error) {
        // Other agents of the user can remove a folder of their profile at any time.
        if (error.code === 'ENOENT' && !this.isOwn(folder)) return
        throw error
      }
      if (!Array.isArray(entries)) entries = [...entries.values()]
      else if (entries.some(entry => entry.isSymbolicLink())) this.lists.set(folder, entries)
      const repository = entries.some(entry => entry.name === 'HEAD')
      const names = []
      let links = 0
      for (const entry of entries) {
        const path = join(folder, entry.name)
        if (this.skipped.has(path) || workspace(path)) continue
        if (entry.isSymbolicLink()) {
          // The daemon expects an answer in time. Do not block this process.
          if (++links % 64 === 0) await setImmediate()
          this.checkTime()
          this.protect(path, { named: true, start: folder, name: entry.name })
        } else if (entry.isFile()) names.push(entry.name)
        else if (entry.isDirectory() && !flat && !(repository && gitData.has(entry.name))) this.add(path)
      }
      if (names.length) this.loaded.push({ folder, names })
    })
  }

  /**
   * Another name of a protected file can be in an open folder of the project.
   * Protect each one. Both lists can be large, and most often one of them has no
   * file with a second name. Read the shorter list first.
   */
  async hardLinks(files) {
    const count = lists => lists.reduce((sum, { names }) => sum + names.length, 0)
    const own = count(files) < count(this.loaded)
    const [first, second] = own ? [files, this.loaded] : [this.loaded, files]
    const shared = new Map()
    await this.manyNames(first, (id, path) => shared.set(id, [...shared.get(id) ?? [], path]))
    if (shared.size) await this.manyNames(second, (id, path) => {
      for (const other of shared.get(id) ?? []) this.keep(own ? other : path)
    })
  }

  /** Report each file that has more than one name. */
  async manyNames(lists, found) {
    const paths = (function* () {
      for (const { folder, names } of lists) for (const name of names) yield join(folder, name)
    })()
    await pool(() => paths.next().value, async path => {
      this.checkTime()
      let stat
      try { stat = await lstat(path) } catch (error) {
        if (error.code === 'ENOENT' && !this.isOwn(path)) return
        throw error
      }
      if (stat.isFile() && stat.nlink > 1) found(stat.dev + ':' + stat.ino, path)
    })
  }
}
