// Stand in for the single launchd lookup in a private test directory. The
// installer is a synthetic child that exits as soon as its input pipe closes.
#include <errno.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

pid_t od_installer_pid(void)
{
    static int reads;
    bool guard = strcmp(getprogname(), "open-defense-update-guard") == 0;
    if (guard && !access("crash-guard", F_OK)) _exit(8);
    FILE *job = fopen("installer", "r");
    if (!job) return 0;
    int pid = 0;
    int fields = fscanf(job, "%d", &pid);
    fclose(job);
    if (fields != 1 || pid <= 1 || (kill(pid, 0) && errno == ESRCH)) return 0;
    if (guard && ++reads == 2) {
        FILE *watching = fopen("watching", "w");
        if (watching) fclose(watching);
    }
    return pid;
}
