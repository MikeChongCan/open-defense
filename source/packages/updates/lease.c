// The lock closes the admission race. Its version marker covers the interval
// between the old process exiting and Sparkle starting the replacement.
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
        st.st_uid != geteuid() || (st.st_mode & 07777) != 0600 || flock(fd, operation | LOCK_NB)) {
        close(fd);
        return -1;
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

static int enter(const uint8_t *dir, size_t len, int operation)
{
    int fd = open_gate(dir, len, operation);
    if (fd < 0) return -1;
    if (lseek(fd, 0, SEEK_END) == 0) return fd;
    close(fd);
    return -1;
}

static int shared_install = -1;

int32_t od_enter(const uint8_t *dir, size_t len)
{
    char bundle[PATH_MAX];
    if (shared_install >= 0 || !installation(bundle)) return -1;
    int fd = enter(dir, len, LOCK_SH);
    if (fd < 0 || !bundle[0]) return fd;
    shared_install = enter((const uint8_t *)bundle, strlen(bundle), LOCK_SH);
    if (shared_install >= 0) return fd;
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

// An aborted download can reopen admission. Do not clear on normal process exit.
void od_cancel_update(void)
{
    for (int i = 0; i < count; ++i) {
        int fd = exclusive[i];
        if (fd < 0) continue;
        if (!ftruncate(fd, 0)) fsync(fd);
        close(fd);
        exclusive[i] = -1;
    }
}

bool od_reserve_update(const char *version)
{
    if (exclusive[0] >= 0) return true;
    size_t n = version ? strlen(version) : 0;
    if (!count || !n || n > 64 || strspn(version, "0123456789.") != n) return false;
    for (int i = 0; i < count; ++i) {
        exclusive[i] = enter((const uint8_t *)gates[i], strlen(gates[i]), LOCK_EX);
        if (exclusive[i] < 0) {
            for (int j = 0; j < i; ++j) {
                close(exclusive[j]);
                exclusive[j] = -1;
            }
            return false;
        }
    }
    for (int i = 0; i < count; ++i) {
        if (write(exclusive[i], version, n) != (ssize_t)n || fsync(exclusive[i])) {
            od_cancel_update();
            return false;
        }
    }
    return true;
}

static bool installed(const uint8_t *dir, size_t len, const uint8_t *version, size_t size)
{
    int fd = open_gate(dir, len, LOCK_EX);
    if (fd < 0) {
        // A separately started daemon or an uncontained CLI can already own a lease.
        int shared = enter(dir, len, LOCK_SH);
        if (shared >= 0) close(shared);
        return shared >= 0;
    }
    char target[65];
    ssize_t n = read(fd, target, sizeof(target));
    bool ok = n == 0 || (n == (ssize_t)size && !memcmp(version, target, size) &&
                         !ftruncate(fd, 0) && !fsync(fd));
    close(fd);
    return ok;
}

bool od_installed(const uint8_t *dir, size_t len, const uint8_t *version, size_t size)
{
    if (exclusive[0] >= 0) return false;
    count = 0;
    if (!len || len >= PATH_MAX || memchr(dir, 0, len) || !size || size > 64 ||
        !installation(gates[1])) return false;
    memcpy(gates[0], dir, len);
    gates[0][len] = 0;
    int required = gates[1][0] && strcmp(gates[0], gates[1]) ? 2 : 1;
    for (int i = 0; i < required; ++i) {
        if (!installed((const uint8_t *)gates[i], strlen(gates[i]), version, size)) return false;
    }
    count = required;
    return true;
}
