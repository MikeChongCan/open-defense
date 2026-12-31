// Blood does not accept a .tar.xz framework archive with versioned symlinks.
// scripts/bundle builds this typed adapter against the verified headers.
#include <dlfcn.h>
#include "bridge.h"

static ODUpdateStep *step;

bool od_update_init(const uint8_t *dir, size_t len, const uint8_t *version, size_t count)
{
    if (!od_installed(dir, len, version, count)) return false;
    void *library = dlopen("@executable_path/../Frameworks/OpenDefenseUpdates.dylib",
                           RTLD_LOCAL | RTLD_NOW | RTLD_FIRST);
    ODStartUpdates *start = library ? (ODStartUpdates *)dlsym(library, "od_start_updates") : NULL;
    if (start) step = start(od_reserve_update, od_cancel_update);
    return step != NULL;
}

int32_t od_update_step(bool cancel)
{
    return step ? step(cancel) : 0;
}
