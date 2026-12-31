// Terminal checks on the session's private PTY. The test drives the user's side.
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

#define REQUIRE(check) do { if (!(check)) { printf("check failed at %d errno=%d\n", __LINE__, errno); return 1; } } while (0)

// The kernel's answer for this process, without a descriptor for the device.
extern int sandbox_check(pid_t pid, const char *operation, int type, ...);
enum { PATH_FILTER = 1 };

static volatile sig_atomic_t interrupts, resizes;
static void count(int sig) { if (sig == SIGINT) interrupts++; else resizes++; }

static bool allowed(const char *operation, const char *path) {
    return sandbox_check(getpid(), operation, PATH_FILTER, path) == 0;
}

static bool refused(const char *path, int flags) {
    int fd = open(path, flags | O_NOCTTY);
    if (fd >= 0) close(fd);
    return fd < 0 && (errno == EPERM || errno == EACCES);
}

static bool wait_for(volatile sig_atomic_t *value) {
    for (int i = 0; i < 500 && !*value; ++i) usleep(10000);
    return *value == 1;
}

int main(void) {
    int tty = open("/dev/tty", O_RDWR);
    REQUIRE(tty >= 0 && isatty(tty));
    REQUIRE(tcgetpgrp(tty) == getpgrp() && tcgetsid(tty) == getsid(0));
    struct termios before, raw, now;
    REQUIRE(tcgetattr(0, &before) == 0 && (before.c_lflag & (ICANON | ECHO | ISIG)));
    for (int i = 0; i < 2; ++i) {
        int fd = i ? tty : 0;
        raw = before;
        cfmakeraw(&raw);
        REQUIRE(tcsetattr(fd, TCSANOW, &raw) == 0);
        REQUIRE(tcgetattr(0, &now) == 0 && !(now.c_lflag & (ICANON | ECHO | ISIG)));
        // A raw terminal delivers Ctrl-C as a byte.
        REQUIRE(write(tty, "raw\r\n", 5) == 5);
        char key = 0;
        REQUIRE(read(fd, &key, 1) == 1 && key == 3);
        REQUIRE(tcsetattr(fd, TCSANOW, &before) == 0);
        // Darwin also sets PENDIN on the way back. Compare the modes only.
        const tcflag_t modes = ICANON | ECHO | ISIG | IEXTEN;
        REQUIRE(tcgetattr(0, &now) == 0 && (now.c_lflag & modes) == (before.c_lflag & modes));
    }
    // Devices for a second terminal that the test owns, and for this one.
    char other[64], own[64];
    FILE *names = fopen("terminals", "r");
    REQUIRE(names && fscanf(names, "%63s", other) == 1);
    fclose(names);
    REQUIRE(ioctl(tty, TIOCGWINSZ, &(struct winsize){0}) == 0);
    REQUIRE(refused(other, O_RDONLY) && refused(other, O_WRONLY) && refused(other, O_RDWR));
    REQUIRE(refused("/dev/ptmx", O_RDWR));
    const char *operations[] = {"file-read-data", "file-write-data", "file-ioctl"};
    for (int i = 0; i < 3; ++i) REQUIRE(!allowed(operations[i], other));
    int controlled = 0;
    for (int i = 0; i < 1000; ++i) {
        snprintf(own, sizeof(own), "/dev/ttys%03d", i);
        if (allowed("file-ioctl", own)) controlled++;
        REQUIRE(!allowed("file-read-data", own) && !allowed("file-write-data", own));
    }
    REQUIRE(controlled == 1);

    signal(SIGINT, count);
    signal(SIGWINCH, count);
    puts("interrupt");
    fflush(stdout);
    REQUIRE(wait_for(&interrupts));
    puts("resize");
    fflush(stdout);
    REQUIRE(wait_for(&resizes));
    struct winsize size;
    REQUIRE(ioctl(0, TIOCGWINSZ, &size) == 0 && size.ws_row == 41 && size.ws_col == 97);
    puts("terminal checks passed");
    return 9;
}
