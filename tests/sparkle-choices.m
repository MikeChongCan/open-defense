// Drive the adapter through the first Install click, download and final choice.
// Override only the interactive base class here. No test hooks ship in the app.
#import <Sparkle/Sparkle.h>

@interface Dialogs : SPUStandardUserDriver
@property(nonatomic) SPUUserUpdateChoice finalChoice;
@end

@implementation Dialogs
- (void)showUpdateFoundWithAppcastItem:(SUAppcastItem *)item state:(SPUUserUpdateState *)state
                                  reply:(void (^)(SPUUserUpdateChoice))reply {
    reply(SPUUserUpdateChoiceInstall);
}
- (void)showDownloadInitiatedWithCancellation:(void (^)(void))cancellation {}
- (void)showDownloadDidReceiveDataOfLength:(uint64_t)length {}
- (void)showReadyToInstallAndRelaunch:(void (^)(SPUUserUpdateChoice))reply {
    reply(self.finalChoice);
}
@end

#define SPUStandardUserDriver Dialogs
#import "../source/packages/updates/sparkle.m"
#undef SPUStandardUserDriver

static int reservations, cancellations;
static int32_t stage(void) { ++reservations; return 1; }
static void cancel(void) { ++cancellations; }
static pid_t job = 123;
static pid_t installer(void) { return job; }

int main(void) {
    @autoreleasepool {
        stageUpdate = stage;
        liveInstaller = installer;
        cancelUpdate = cancel;
        driver = [[ODDriver alloc] initWithHostBundle:NSBundle.mainBundle delegate:nil];
        driver.updater = [[SPUUpdater alloc] initWithHostBundle:NSBundle.mainBundle
                            applicationBundle:NSBundle.mainBundle userDriver:driver delegate:driver];
        id item = NSNull.null;
        __block int replies = 0;
        [driver showUpdateFoundWithAppcastItem:item state:item reply:^(SPUUserUpdateChoice choice) {
            if (choice == SPUUserUpdateChoiceInstall) ++replies;
        }];
        if (replies != 1 || reservations || step() != Idle) return 1;
        [driver showDownloadInitiatedWithCancellation:^{}];
        [driver showDownloadDidReceiveDataOfLength:128];
        if (reservations || cancellations || step() != Idle) return 2;
        [driver updater:driver.updater willExtractUpdate:item];
        if (reservations != 1 || step() != Preparing) return 3;

        // Sparkle treats Dismiss as install-on-quit. The adapter must cancel it.
        driver.finalChoice = SPUUserUpdateChoiceDismiss;
        [driver showReadyToInstallAndRelaunch:^(SPUUserUpdateChoice choice) {
            if (choice == SPUUserUpdateChoiceSkip) ++replies;
        }];
        if (replies != 2 || cancellations != 1 || step() != Aborted || step() != Idle) return 4;

        [driver updater:driver.updater willExtractUpdate:item];
        if (reservations != 2 || step() != Preparing) return 5;
        driver.finalChoice = SPUUserUpdateChoiceInstall;
        [driver showReadyToInstallAndRelaunch:^(SPUUserUpdateChoice choice) {
            if (choice == SPUUserUpdateChoiceInstall) ++replies;
        }];
        if (replies != 3 || cancellations != 1 || step() != Relaunching) return 6;
        // The installer can fail between the reply and Sparkle's relaunch veto.
        job = 0;
        if ([driver updaterShouldRelaunchApplication:driver.updater]) return 7;
        if (cancellations != 2 || step() != Aborted || step() != Idle) return 8;
        puts("Verified simulated Install, download, staging, dismissal, relaunch and installer loss.");
        return 0;
    }
}
