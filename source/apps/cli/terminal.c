#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <sys/socket.h>
#include <termios.h>
#include <unistd.h>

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
    pid_t child = -1;
    posix_spawnattr_t attr;
    if (posix_spawnattr_init(&attr)) return -1;
    posix_spawn_file_actions_t actions;
    if (!posix_spawn_file_actions_init(&actions)) {
        int err = posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT);
        for (int i = 0; !err && i < 3; ++i)
            err = posix_spawn_file_actions_addinherit_np(&actions, i);
        if (!err && posix_spawn(&child, path, &actions, &attr, argv, env)) child = -1;
        posix_spawn_file_actions_destroy(&actions);
    }
    posix_spawnattr_destroy(&attr);
    if (child < 0) return -1;
    // The CLI keeps the lease and observation socket. Only the foreground
    // agent handles terminal interrupts. Do not give it either descriptor.
    struct sigaction ignore = {.sa_handler = SIG_IGN}, old_int, old_quit;
    sigaction(SIGINT, &ignore, &old_int);
    sigaction(SIGQUIT, &ignore, &old_quit);
    int status;
    pid_t done;
    do { done = waitpid(child, &status, 0); } while (done < 0 && errno == EINTR);
    sigaction(SIGINT, &old_int, NULL);
    sigaction(SIGQUIT, &old_quit, NULL);
    if (done != child) return -1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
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
