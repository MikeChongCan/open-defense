// Stand in for desktop processes without a window or network check.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../source/packages/updates/bridge.h"

int main(int argc, const char **argv)
{
    const char *state = getenv("OD_STATE");
    if (!state || argc > 2) return 1;
    if (!od_update_init((const uint8_t *)state, strlen(state), true)) return 2;
    if (argc == 1) return 0;
    if (!strcmp(argv[1], "admit")) {
        int32_t lease = od_enter((const uint8_t *)state, strlen(state));
        if (lease < 0) return 5;
        od_leave(lease);
        return 0;
    }
    if (!strcmp(argv[1], "busy")) return od_update_busy() ? 4 : 0;
    if (!strcmp(argv[1], "staged") && od_update_step() != 1) return 3;
    puts("ready");
    fflush(stdout);
    if (getchar() == 'x') od_cancel_update();
    return 0;
}
