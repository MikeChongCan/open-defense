// Locks belong to open file descriptions. Ignore bytes left by old builds.
#include "bridge.h"
#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static int open_gate(const uint8_t *dir, size_t len, int operation)
{
    if (!len || len >= PATH_MAX || dir[0] != '/' || memchr(dir, 0, len)) return -1;
    char path[PATH_MAX];
    memcpy(path, dir, len);
    path[len] = 0;
    if (mkdir(path, 0700) && errno != EEXIST) return -1;
    int root = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (root < 0) return -1;
    struct stat st;
    bool safe = !fstat(root, &st) && st.st_uid == geteuid() && (st.st_mode & 07777) == 0700;
    int fd = safe ? openat(root, "update.lock", O_RDWR | O_CREAT | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC, 0600) : -1;
    close(root);
    if (fd < 0) return -1;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1 ||
        st.st_uid != geteuid() || (st.st_mode & 07777) != 0600) {
        close(fd);
        return -1;
    }
    if (flock(fd, operation | LOCK_NB)) {
        int result = errno == EWOULDBLOCK ? -2 : -1;
        close(fd);
        return result;
    }
    return fd;
}

// OD_STATE can vary between daemons launched from the same installation.
// Coordinate all three bundled executables under the same login home as well.
// Nothing is written in the signed bundle. Unbundled tools need only OD_STATE.
static bool installation(char out[PATH_MAX])
{
    char path[PATH_MAX], real[PATH_MAX];
    uint32_t size = sizeof(path);
    out[0] = 0;
    if (_NSGetExecutablePath(path, &size) || !realpath(path, real)) return false;
    char *leaf = strrchr(real, '/');
    if (!leaf) return false;
    if (strcmp(leaf, "/Open Defense") && strcmp(leaf, "/open-defense-daemon") &&
        strcmp(leaf, "/open-defense")) return true;
    *leaf = 0;
    const char suffix[] = ".app/Contents/MacOS";
    size_t n = strlen(real);
    if (n < sizeof(suffix) || strcmp(real + n + 1 - sizeof(suffix), suffix)) return true;
    const char *home = getenv("HOME");
    if (!home || *home != '/') return false;
    int len = snprintf(path, sizeof(path), "%s/.open-defense", home);
    if (len <= 0 || (size_t)len >= sizeof(path) || (mkdir(path, 0700) && errno != EEXIST)) return false;
    struct stat st;
    if (lstat(path, &st) || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() ||
        (st.st_mode & 07777) != 0700) return false;
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    char key[33];
    CC_SHA256(real, (CC_LONG)n, digest);
    for (int i = 0; i < 16; ++i) snprintf(key + 2 * i, 3, "%02x", digest[i]);
    len = snprintf(out, PATH_MAX, "%s/install-%s", path, key);
    return len > 0 && len < PATH_MAX;
}

static int shared_install = -1;

int32_t od_enter(const uint8_t *dir, size_t len)
{
    char bundle[PATH_MAX];
    if (shared_install >= 0 || !installation(bundle)) return -1;
    int fd = open_gate(dir, len, LOCK_SH);
    if (fd < 0 || !bundle[0]) return fd;
    int second = open_gate((const uint8_t *)bundle, strlen(bundle), LOCK_SH);
    // If both the app and guard were killed, the actual running job still
    // prevents a new session. Never use a recorded PID or an elapsed timeout.
    if (second >= 0 && !od_installer_pid()) {
        shared_install = second;
        return fd;
    }
    if (second >= 0) close(second);
    close(fd);
    return -1;
}

void od_leave(int32_t fd)
{
    if (fd < 0) return;
    if (shared_install >= 0) close(shared_install);
    shared_install = -1;
    close(fd);
}

static int exclusive[2] = {-1, -1};
static char gates[2][PATH_MAX];
static int count;

// Configuration must not acquire a lock or make startup depend on a version.
bool od_configure(const uint8_t *dir, size_t len)
{
    if (exclusive[0] >= 0) return false;
    count = 0;
    if (!len || len >= PATH_MAX || dir[0] != '/' || memchr(dir, 0, len) ||
        !installation(gates[1])) return false;
    memcpy(gates[0], dir, len);
    gates[0][len] = 0;
    count = gates[1][0] && strcmp(gates[0], gates[1]) ? 2 : 1;
    return true;
}

bool od_update_busy(void)
{
    for (int i = 0; i < count; ++i) {
        int fd = open_gate((const uint8_t *)gates[i], strlen(gates[i]), LOCK_SH);
        if (fd == -2) return true;
        if (fd >= 0) close(fd);
    }
    return count && gates[1][0] && od_installer_pid() > 0;
}

void od_cancel_update(void)
{
    od_finish_handoff();
    for (int i = 0; i < count; ++i) {
        if (exclusive[i] >= 0) close(exclusive[i]);
        exclusive[i] = -1;
    }
}

int32_t od_reserve_update(void)
{
    if (exclusive[0] >= 0) return 1;
    if (!count) return -1;
    for (int i = 0; i < count; ++i) {
        int fd = open_gate((const uint8_t *)gates[i], strlen(gates[i]), LOCK_EX);
        if (fd < 0) {
            od_cancel_update();
            return fd == -2 ? 0 : -1;
        }
        exclusive[i] = fd;
    }
    return 1;
}

// 0 means sessions are finishing. Never let Sparkle stage without a guard.
int32_t od_stage_update(void)
{
    // A controller and guard can both die while the installer survives.
    // Refuse to replace that job with a second Sparkle installation.
    if (exclusive[0] < 0 && od_installer_pid() > 0) return -1;
    int32_t result = od_reserve_update();
    if (result != 1) return result;
    if (od_handoff(exclusive[0], exclusive[count - 1])) return 1;
    od_cancel_update();
    return -1;
}
