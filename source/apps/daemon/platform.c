#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static volatile sig_atomic_t stopping;
static int lock_fd = -1;
static char path[PATH_MAX];
static void stop(int sig) { stopping = sig; }

bool od_stopping(void) { return stopping != 0; }

bool od_private_dir(const char *dir) {
    struct stat st;
    return (mkdir(dir, 0700) == 0 || errno == EEXIST) &&
           lstat(dir, &st) == 0 && S_ISDIR(st.st_mode) &&
           st.st_uid == geteuid() && (st.st_mode & 07777) == 0700;
}

bool od_setup(const uint8_t *bytes, size_t len) {
    if (len == 0 || len >= PATH_MAX - 16 || bytes[0] != '/' || memchr(bytes, 0, len)) return false;
    umask(077);
    char dir[PATH_MAX], resolved[PATH_MAX];
    memcpy(dir, bytes, len);
    dir[len] = 0;
    if (!od_private_dir(dir) || !realpath(dir, resolved) || strcmp(dir, resolved)) return false;
    snprintf(path, sizeof(path), "%s/daemon.lock", dir);
    lock_fd = open(path, O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600);
    struct stat st;
    if (lock_fd < 0 || fstat(lock_fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1 ||
        st.st_uid != geteuid() || flock(lock_fd, LOCK_EX | LOCK_NB)) return false;

    // The lock excludes live daemons. Only remove our own stale socket.
    snprintf(path, sizeof(path), "%s/control.sock", dir);
    if (lstat(path, &st) == 0) {
        if (!S_ISSOCK(st.st_mode) || st.st_uid != geteuid() || unlink(path)) return false;
    } else if (errno != ENOENT) return false;
    signal(SIGPIPE, SIG_IGN);
    signal(SIGINT, stop);
    signal(SIGTERM, stop);
    return true;
}

void od_cleanup(void) {
    struct stat st;
    if (lstat(path, &st) == 0 && S_ISSOCK(st.st_mode) && st.st_uid == geteuid()) unlink(path);
    if (lock_fd >= 0) close(lock_fd);
}

// A bundled daemon owns only its parent's pipe. Closing the writer requests
// a drain, even if the desktop crashed. No other client can request shutdown.
static bool managed, draining;

bool od_manage(void) {
    struct stat st;
    if (fstat(STDIN_FILENO, &st) || !S_ISFIFO(st.st_mode) ||
        fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK)) return false;
    managed = true;
    return true;
}

bool od_draining(void) {
    if (managed && !draining) {
        char byte;
        ssize_t n = read(STDIN_FILENO, &byte, 1);
        if (n >= 0 || (errno != EAGAIN && errno != EINTR)) draining = true;
    }
    return draining;
}
