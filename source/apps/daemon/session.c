#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <util.h>

extern bool od_private_dir(const char *);

// Helpers that are stopped but not reaped. A session leader cannot finish its
// exit until the client reads the last terminal output or closes the terminal.
// Never wait for a client: a stalled one must not stop the other sessions.
enum { CLIENTS = 64, ENDING = 2 * CLIENTS };
static pid_t ending[ENDING];

static bool absolute(const uint8_t *data, size_t n, char *out) {
    if (n == 0 || n >= PATH_MAX || data[0] != '/' || memchr(data, 0, n)) return false;
    char path[PATH_MAX];
    memcpy(path, data, n);
    path[n] = 0;
    return realpath(path, out) != NULL;
}

// Keep the source descriptors clear of the five target numbers in the child.
static bool relocate(int *fd) {
    if (*fd > 4) return true;
    int spare = fcntl(*fd, F_DUPFD_CLOEXEC, 5);
    if (spare < 0) return false;
    close(*fd);
    *fd = spare;
    return true;
}

static pid_t start(char **argv, char **env, int control, int slave) {
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attr;
    if (posix_spawn_file_actions_init(&actions)) return -1;
    if (posix_spawnattr_init(&attr)) {
        posix_spawn_file_actions_destroy(&actions);
        return -1;
    }
    pid_t pid = -1;
    // Replace the child below. It inherits no daemon files.
    int err = posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETEXEC | POSIX_SPAWN_CLOEXEC_DEFAULT);
    for (int i = 0; i < 3 && !err; ++i)
        err = posix_spawn_file_actions_addopen(&actions, i, "/dev/null", O_RDWR, 0);
    if (!err) err = posix_spawn_file_actions_adddup2(&actions, control, 3);
    if (!err) err = posix_spawn_file_actions_adddup2(&actions, slave, 4);
    if (!err) pid = fork();
    if (pid == 0) {
        // Use only async-signal-safe calls here. The new session has the private
        // terminal as its controlling terminal, never the user's.
        if (setsid() > 0 && ioctl(slave, TIOCSCTTY, 0) == 0)
            posix_spawn(NULL, argv[0], &actions, &attr, argv, env);
        _exit(126);
    }
    posix_spawnattr_destroy(&attr);
    posix_spawn_file_actions_destroy(&actions);
    return pid;
}

// Each project has its own home, so that no session can prepare files for an
// agent that works on a different project.
static bool project_home(const char *state, const char *agent, const char *project,
                         char *home, size_t size) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    char key[33], path[PATH_MAX];
    CC_SHA256(project, (CC_LONG)strlen(project), digest);
    for (int i = 0; i < 16; ++i) snprintf(key + 2 * i, 3, "%02x", digest[i]);
    int base = snprintf(path, sizeof(path), "%s/%s", state, agent);
    if (base < 0 || (size_t)base > size - 64 || !od_private_dir(path)) return false;
    snprintf(home, size, "%s/projects", path);
    if (!od_private_dir(home)) return false;
    snprintf(home, size, "%s/projects/%s", path, key);
    return od_private_dir(home);
}

int32_t od_spawn(const uint8_t *root, size_t root_n, const uint8_t *cwd, size_t cwd_n,
                 const uint8_t *bin, size_t bin_n, int32_t agent, int32_t *channel, int32_t *master) {
    char state[PATH_MAX], project[PATH_MAX], executable[PATH_MAX], path[PATH_MAX], real[PATH_MAX];
    uint32_t size = sizeof(path);
    int slots = 0;
    for (int i = 0; i < ENDING; ++i) slots += ending[i] == 0;
    if (slots < CLIENTS) return -1;
    if ((agent != 1 && agent != 2) || !absolute(root, root_n, state) ||
        _NSGetExecutablePath(path, &size) || !realpath(path, real)) return -1;
    if (!absolute(cwd, cwd_n, project)) return -4;
    if (!absolute(bin, bin_n, executable) || access(executable, X_OK)) return -2;
    char guard[PATH_MAX];
    if (!dirname_r(real, guard) || strlen(guard) > PATH_MAX - 48 || strlen(state) > PATH_MAX - 32) return -1;
    char node[PATH_MAX], helper[PATH_MAX], home[PATH_MAX], tmp[PATH_MAX], proxy[PATH_MAX], config[PATH_MAX];
    char terminal[128];
    char *name = agent == 1 ? "claude" : "codex";
    const char suffix[] = "/Contents/MacOS";
    size_t n = strlen(guard);
    if (n >= sizeof(suffix) && strcmp(guard + n - sizeof(suffix) + 1, suffix) == 0) {
        guard[n - sizeof(suffix) + 1] = 0; // Protect the entire app, including its frameworks.
        snprintf(node, sizeof(node), "%s/Contents/MacOS/node", guard);
        snprintf(helper, sizeof(helper), "%s/Contents/Resources/srt-host/host.ts", guard);
    } else {
        snprintf(node, sizeof(node), "%s/srt-host/node", guard);
        snprintf(helper, sizeof(helper), "%s/srt-host/host.ts", guard);
    }
    snprintf(proxy, sizeof(proxy), "%s/proxy", state);
    if (access(node, X_OK) || access(helper, R_OK)) return -3;
    if (!project_home(state, name, project, home, sizeof(home))) return -5;
    // An explicit CODEX_HOME must already be a directory on first launch.
    int fits = snprintf(config, sizeof(config), "%s/.%s", home, name);
    if (fits < 0 || (size_t)fits >= sizeof(config)) return -5;
    snprintf(tmp, sizeof(tmp), "%s/tmp", home);
    if (!od_private_dir(config) || !od_private_dir(tmp) || !od_private_dir(proxy)) return -5;

    char host_home[PATH_MAX + 8], host_tmp[PATH_MAX + 8];
    snprintf(host_home, sizeof(host_home), "HOME=%s", state);
    snprintf(host_tmp, sizeof(host_tmp), "TMPDIR=%s", proxy);
    char *env[] = {host_home, host_tmp, "PATH=/usr/bin:/bin",
                   "UV_THREADPOOL_SIZE=16", NULL}; // The project scan reads folders in parallel.
    char *argv[] = {node, helper, project, home, executable, guard, state, terminal, NULL};
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair)) return -1;
    int primary = -1, slave = -1;
    struct winsize initial = {.ws_row = 24, .ws_col = 80};
    pid_t pid = -1;
    if (!openpty(&primary, &slave, terminal, NULL, &initial) && relocate(&pair[1]) && relocate(&slave))
        pid = start(argv, env, pair[1], slave);
    if (slave >= 0) close(slave);
    close(pair[1]);
    if (pid <= 0) {
        close(pair[0]);
        if (primary >= 0) close(primary);
        return -1;
    }
    *channel = pair[0];
    *master = primary;
    return pid;
}

bool od_send_terminal(int32_t fd, int32_t master) {
    char tag = 'T';
    struct iovec data = {.iov_base = &tag, .iov_len = 1};
    union { struct cmsghdr header; char bytes[CMSG_SPACE(sizeof(int))]; } control = {0};
    struct msghdr message = {.msg_iov = &data, .msg_iovlen = 1,
        .msg_control = control.bytes, .msg_controllen = sizeof(control.bytes)};
    struct cmsghdr *header = CMSG_FIRSTHDR(&message);
    header->cmsg_level = SOL_SOCKET;
    header->cmsg_type = SCM_RIGHTS;
    header->cmsg_len = CMSG_LEN(sizeof(int));
    memcpy(CMSG_DATA(header), &master, sizeof(master));
    return sendmsg(fd, &message, 0) == 1;
}

// Keep the leader unreaped until its group is signalled, so that the number
// cannot belong to another group. Report whether the leader is gone.
static bool stop_group(pid_t pid) {
    kill(-pid, SIGKILL);
    kill(pid, SIGKILL);
    pid_t result = waitpid(pid, NULL, WNOHANG);
    return result == pid || (result < 0 && errno == ECHILD);
}

void od_reap(void) {
    for (int i = 0; i < ENDING; ++i)
        if (ending[i] && stop_group(ending[i])) ending[i] = 0;
}

void od_finish(int32_t pid) {
    if (pid <= 1 || stop_group(pid)) return;
    // od_spawn keeps a free slot for each live session.
    for (int i = 0; i < ENDING; ++i) {
        if (ending[i]) continue;
        ending[i] = pid;
        return;
    }
}

// At shutdown each group has its signal. Wait only a short time for the exits.
void od_reap_all(void) {
    for (int turn = 0; turn < 100; ++turn) {
        od_reap();
        bool done = true;
        for (int i = 0; i < ENDING; ++i) done = done && !ending[i];
        if (done) return;
        usleep(10000);
    }
}

bool od_quiet(void) {
    for (int i = 0; i < ENDING; ++i) if (ending[i]) return false;
    return true;
}
