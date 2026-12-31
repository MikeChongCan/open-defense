// Check linkage and symbol resolution without creating an app or invoking Sparkle.
#include <dlfcn.h>
#include <stdio.h>

int main(void) {
    void *handle = dlopen("@executable_path/../Frameworks/OpenDefenseUpdates.dylib",
                          RTLD_LOCAL | RTLD_NOW | RTLD_FIRST);
    if (handle && dlsym(handle, "od_start_updates")) return 0;
    fprintf(stderr, "%s\n", dlerror());
    return 1;
}
