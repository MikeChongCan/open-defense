import { userInfo } from 'node:os'

/**
 * The account home, only from the OS. No argument or variable can change it.
 * Tests use tests/host/account.mjs in its place. See scripts/build-test.
 */
export const accountHome = () => userInfo().homedir
