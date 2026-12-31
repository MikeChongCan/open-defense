// Stand in for the old and new desktop processes without a window or updater.
#include <stdlib.h>
#include <string.h>
#include "../source/packages/updates/bridge.h"

int main(int argc, const char **argv) {
    const char *state = getenv("OD_STATE");
    if (!state || argc < 2 || argc > 3) return 1;
    if (!od_installed((const uint8_t *)state, strlen(state),
                      (const uint8_t *)argv[1], strlen(argv[1]))) return 2;
    if (argc == 3 && !od_reserve_update(argv[2])) return 3;
    return 0;
}
