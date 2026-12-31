// Exercise the actual adapter's start path and staging callback. No NSApp,
// application loop, UI or update check. Stand-ins never touch real locks or jobs.
#import "../source/packages/updates/sparkle.m"
#include <stdio.h>

static int stages, cancels;
static int32_t stage(void) { ++stages; return 1; }
static void cancel(void) { ++cancels; }
static pid_t installer(void) { return 123; }

int main(void) {
    @autoreleasepool {
        NSError *error = nil;
        stageUpdate = stage;
        liveInstaller = installer;
        cancelUpdate = cancel;
        BOOL started = startSparkle(NSBundle.mainBundle, &error);
        printf("started=%d\n", started);
        if (!started) {
            fprintf(stderr, "%s\n", error.localizedDescription.UTF8String);
            return 1;
        }
        if (stages || step() != Idle || [driver updaterShouldRelaunchApplication:driver.updater]) return 2;
        [driver updater:driver.updater willExtractUpdate:(id)[NSNull null]];
        if (stages != 1 || step() != Preparing || ![driver updaterShouldRelaunchApplication:driver.updater]) return 3;
        [driver updater:driver.updater didAbortWithError:[NSError errorWithDomain:@"test" code:1 userInfo:nil]];
        if (cancels != 1 || step() != Aborted || step() != Idle) return 4;
        return 0;
    }
}
