#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <sys/socket.h>
#include <termios.h>
#include <unistd.h>

static pid_t spawn(const char *path, char *const argv[], char *const env[]) {
    pid_t child = -1;
    posix_spawnattr_t attr;
    if (posix_spawnattr_init(&attr)) return -1;
    posix_spawn_file_actions_t actions;
    if (!posix_spawn_file_actions_init(&actions)) {
        int err = posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT);
        for (int i = 0; !err && i < 3; ++i) {
            int flags = fcntl(i, F_GETFD);
            if (flags < 0 || (flags & FD_CLOEXEC))
                err = posix_spawn_file_actions_addopen(&actions, i, "/dev/null", O_RDWR, 0);
            else
                err = posix_spawn_file_actions_addinherit_np(&actions, i);
        }
        if (!err && posix_spawn(&child, path, &actions, &attr, argv, env)) child = -1;
        posix_spawn_file_actions_destroy(&actions);
    }
    posix_spawnattr_destroy(&attr);
    return child;
}

static void ignore_signal(int signal) { (void)signal; }

static int spawn_and_wait(const char *path, char *const argv[], char *const env[], bool supervisor) {
    // Caught signals reset on exec. The agent stays in the foreground process
    // group and receives its terminal signals with the normal dispositions.
    const int signals[] = {SIGINT, SIGQUIT, SIGCHLD, SIGHUP, SIGTERM};
    struct sigaction old[5], action = {.sa_handler = ignore_signal};
    sigemptyset(&action.sa_mask);
    int installed = 0, count = supervisor ? 5 : 3;
    while (installed < count && !sigaction(signals[installed], &action, &old[installed])) installed++;
    pid_t child = installed == count ? spawn(path, argv, env) : -1;
    int status = 0;
    pid_t done = -1;
    if (child > 0) {
        do { done = waitpid(child, &status, 0); } while (done < 0 && errno == EINTR);
    }
    while (installed > 0) {
        installed--;
        sigaction(signals[installed], &old[installed], NULL);
    }
    if (done <= 0) return -1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}

int32_t od_plain_supervise(int32_t agent) {
    char path[PATH_MAX];
    uint32_t size = sizeof(path);
    if ((agent != 1 && agent != 2) || _NSGetExecutablePath(path, &size)) return -1;
    const char *keys[] = {"HOME", "OD_STATE", agent == 1 ? "OD_CLAUDE" : "OD_CODEX"};
    char values[3][PATH_MAX + 10];
    char *env[5] = {"PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin"};
    size_t count = 1;
    for (size_t i = 0; i < 3; ++i) {
        const char *value = getenv(keys[i]);
        if (!value) continue;
        int len = snprintf(values[i], sizeof(values[i]), "%s=%s", keys[i], value);
        if (len < 0 || (size_t)len >= sizeof(values[i])) return -1;
        env[count++] = values[i];
    }
    // The started copy owns the lease and observes the actual agent exit.
    char *argv[] = {"open-defense-session", "--uncontained-session", agent == 1 ? "claude" : "codex", NULL};
    return spawn_and_wait(path, argv, env, false);
}

// Only the explicit --uncontained command reaches this function. Use the
// selected program directly. Do not run a shell or forward arbitrary variables.
int32_t od_plain(const uint8_t *binary, size_t len, const uint8_t *home, size_t n) {
    if (!len || len >= PATH_MAX || binary[0] != '/' || !n || n >= PATH_MAX || home[0] != '/' ||
        memchr(binary, 0, len) || memchr(home, 0, n)) return -1;
    char path[PATH_MAX], env_home[PATH_MAX + 5] = "HOME=";
    memcpy(path, binary, len);
    path[len] = 0;
    memcpy(env_home + 5, home, n);
    env_home[n + 5] = 0;
    char *argv[] = {path, NULL};
    char *env[] = {env_home, "PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin",
                   "LANG=en_US.UTF-8", "TERM=xterm-256color", "SHELL=/bin/sh", NULL};
    return spawn_and_wait(path, argv, env, true);
}

static int receive_master(int fd) {
    char tag;
    struct iovec data = {.iov_base = &tag, .iov_len = 1};
    union { struct cmsghdr header; char bytes[CMSG_SPACE(sizeof(int))]; } control = {0};
    struct msghdr message = {.msg_iov = &data, .msg_iovlen = 1,
        .msg_control = control.bytes, .msg_controllen = sizeof(control.bytes)};
    if (recvmsg(fd, &message, 0) != 1) return -1;
    struct cmsghdr *header = CMSG_FIRSTHDR(&message);
    if (!header || header->cmsg_level != SOL_SOCKET || header->cmsg_type != SCM_RIGHTS ||
        header->cmsg_len != CMSG_LEN(sizeof(int))) return -1;
    int master;
    memcpy(&master, CMSG_DATA(header), sizeof(master));
    char tty[128];
    if (tag != 'T' || (message.msg_flags & MSG_CTRUNC) || ioctl(master, TIOCPTYGNAME, tty) != 0) {
        close(master);
        return -1;
    }
    return master;
}

static volatile sig_atomic_t stop, resize;
static void interrupt_relay(int sig) {
    if (sig == SIGWINCH) resize = 1;
    else stop = 1;
}

static bool write_all(int fd, const char *buf, ssize_t count) {
    while (count > 0 && !stop) {
        ssize_t n = write(fd, buf, (size_t)count);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        count -= n;
        buf += n;
    }
    return count == 0;
}

static bool pump(int master) {
    struct pollfd fds[] = {{master, POLLIN, 0}, {STDIN_FILENO, POLLIN, 0}};
    char buf[8192];
    resize = 1;
    while (!stop) {
        if (resize) {
            resize = 0;
            struct winsize size;
            if (!ioctl(STDIN_FILENO, TIOCGWINSZ, &size)) ioctl(master, TIOCSWINSZ, &size);
        }
        if (poll(fds, 2, -1) < 0) {
            if (errno == EINTR) continue;
            return false;
        }
        if (fds[0].revents) {
            ssize_t n = read(master, buf, sizeof(buf));
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) return !n || errno == EIO;
            if (!write_all(STDOUT_FILENO, buf, n)) return false;
        }
        if (fds[1].revents) {
            ssize_t n = read(STDIN_FILENO, buf, sizeof(buf));
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) return false;
            if (!n) {
                fds[1].fd = -1;
                if (!write_all(master, "\004", 1)) return false;
            } else if (!write_all(master, buf, n)) return false;
        }
    }
    return false;
}

bool od_relay(int32_t fd) {
    int master = receive_master(fd);
    if (master < 0) return false;
    const int signals[] = {SIGWINCH, SIGINT, SIGTERM, SIGHUP, SIGPIPE, SIGQUIT, SIGTSTP};
    struct sigaction old[7], action = {.sa_handler = interrupt_relay};
    sigemptyset(&action.sa_mask);
    int installed = 0;
    while (installed < 7 && !sigaction(signals[installed], &action, &old[installed])) installed++;
    struct termios saved;
    bool tty = isatty(STDIN_FILENO), ready = installed == 7;
    if (tty && ready) {
        ready = tcgetattr(STDIN_FILENO, &saved) == 0;
        if (ready) {
            struct termios raw = saved;
            cfmakeraw(&raw);
            ready = tcsetattr(STDIN_FILENO, TCSANOW, &raw) == 0;
        }
    }
    bool ok = ready && pump(master);
    if (tty && ready) {
        while (tcsetattr(STDIN_FILENO, TCSANOW, &saved) < 0 && errno == EINTR) {}
    }
    close(master);
    while (installed > 0) {
        installed--;
        sigaction(signals[installed], &old[installed], NULL);
    }
    return ok;
}
