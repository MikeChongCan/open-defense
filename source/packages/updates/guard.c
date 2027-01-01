// A single-purpose subprocess. Descriptors 3 and 4 hold the parent's two
// exclusive flocks. No state paths, session sockets, environment or GUI.
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/event.h>
#include <unistd.h>
#include "bridge.h"

// Subscribe first, then check the exact job again so PID reuse cannot make
// us wait for a different process. System-domain jobs can deny NOTE_EXIT.
// In that case recheck the job instead of assuming the installer has exited.
static void wait_for_exit(pid_t pid)
{
    int queue = kqueue();
    if (queue >= 0) {
        struct kevent request, event;
        EV_SET(&request, pid, EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
        if (kevent(queue, &request, 1, NULL, 0, NULL) == 0) {
            if (od_installer_pid() == pid) {
                while (kevent(queue, NULL, 0, &event, 1, NULL) < 0 && errno == EINTR) {}
            }
            close(queue);
            return;
        }
        close(queue);
    }
    usleep(100000);
}

int main(void)
{
    if (fcntl(3, F_GETFD) < 0 || fcntl(4, F_GETFD) < 0) return 1;
    // The writer closes on cancellation, normal relaunch or a controller crash.
    // Follow any installer that became live before that boundary. Once observed,
    // the kernel exit notification remains authoritative even if launchd unloads it.
    struct pollfd pipe = {.fd = STDIN_FILENO, .events = POLLIN};
    bool controller = true;
    for (;;) {
        pid_t pid = od_installer_pid();
        if (pid > 0) {
            wait_for_exit(pid);
        } else if (!controller) {
            return 0;
        } else {
            int n = poll(&pipe, 1, 100);
            if (n > 0 || (n < 0 && errno != EINTR)) controller = false;
        }
    }
}
