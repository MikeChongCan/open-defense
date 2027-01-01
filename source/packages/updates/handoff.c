// Launch a guard before Sparkle is allowed to stage an install on termination.
// dup2 shares the locked file descriptions. There is no unlock/reopen gap.
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <spawn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include "bridge.h"

static int writer = -1;

static void reap(void *context)
{
    pid_t child = (pid_t)(intptr_t)context;
    while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
}

static pid_t spawn_guard(const char *path, int input, int state, int installation)
{
    posix_spawnattr_t attr;
    if (posix_spawnattr_init(&attr)) return -1;
    pid_t pid = -1;
    posix_spawn_file_actions_t actions;
    if (!posix_spawn_file_actions_init(&actions)) {
        // Put the sources above every destination, including when a standard
        // stream was closed in the launching environment.
        int first = fcntl(state, F_DUPFD_CLOEXEC, 5);
        int second = fcntl(installation, F_DUPFD_CLOEXEC, 5);
        char *argv[] = {"open-defense-update-guard", NULL};
        char *env[] = {"PATH=/usr/bin:/bin", NULL};
        if (first >= 0 && second >= 0 &&
            !posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETPGROUP) &&
            !posix_spawnattr_setpgroup(&attr, 0) &&
            !posix_spawn_file_actions_adddup2(&actions, input, STDIN_FILENO) &&
            !posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, "/dev/null", O_WRONLY, 0) &&
            !posix_spawn_file_actions_addopen(&actions, STDERR_FILENO, "/dev/null", O_WRONLY, 0) &&
            !posix_spawn_file_actions_adddup2(&actions, first, 3) &&
            !posix_spawn_file_actions_adddup2(&actions, second, 4)) {
            if (posix_spawn(&pid, path, &actions, &attr, argv, env)) pid = -1;
        }
        if (first >= 0) close(first);
        if (second >= 0) close(second);
        posix_spawn_file_actions_destroy(&actions);
    }
    posix_spawnattr_destroy(&attr);
    return pid;
}

bool od_handoff(int state, int installation)
{
    if (writer >= 0) return true;
    char path[PATH_MAX], real[PATH_MAX];
    uint32_t length = sizeof(path);
    if (_NSGetExecutablePath(path, &length) || !realpath(path, real)) return false;
    char *base = strrchr(real, '/');
    if (!base) return false;
    *base = 0;
    if (strlcat(real, "/open-defense-update-guard", sizeof(real)) >= sizeof(real)) return false;
    int channel[2];
    if (pipe(channel)) return false;
    pid_t guard = -1;
    if (fcntl(channel[1], F_SETFD, FD_CLOEXEC) >= 0) {
        guard = spawn_guard(real, channel[0], state, installation);
    }
    close(channel[0]);
    if (guard < 0) {
        close(channel[1]);
        return false;
    }
    writer = channel[1];
    dispatch_async_f(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), (void *)(intptr_t)guard, reap);
    return true;
}

void od_finish_handoff(void)
{
    if (writer >= 0) close(writer);
    writer = -1;
}
