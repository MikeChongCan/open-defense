// scripts/bundle builds this adapter against the verified Sparkle headers.
#include <dlfcn.h>
#include "bridge.h"

static ODUpdateStep *step;

bool od_update_init(const uint8_t *dir, size_t len, bool menu)
{
    // A busy or unavailable gate only affects installation, never checks.
    od_configure(dir, len);
    if (!menu) return false;
    void *library = dlopen("@executable_path/../Frameworks/OpenDefenseUpdates.dylib",
                           RTLD_LOCAL | RTLD_NOW | RTLD_FIRST);
    ODStartUpdates *start = library ? (ODStartUpdates *)dlsym(library, "od_start_updates") : NULL;
    if (start) step = start(od_stage_update, od_installer_pid, od_cancel_update);
    return step != NULL;
}

int32_t od_update_step(void)
{
    return step ? step() : 0;
}
