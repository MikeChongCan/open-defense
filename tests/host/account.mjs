import { userInfo } from 'node:os'

/**
 * The test form of source/srt-host/account.mjs. scripts/build-test installs it.
 * HOME is the account home. The home of the real user, and a folder in or above
 * it, is refused, so no test can read real agent profiles.
 */
export function accountHome() {
  const home = process.env.HOME
  const real = userInfo().homedir
  if (!home?.startsWith('/') || (home + '/').startsWith(real + '/') || (real + '/').startsWith(home + '/'))
    throw new Error('Set HOME to a synthetic account home')
  return home
}
