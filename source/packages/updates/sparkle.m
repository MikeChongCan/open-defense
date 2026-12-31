// Compiled only by scripts/bundle against the verified Sparkle framework.
#import <AppKit/AppKit.h>
#import <Sparkle/Sparkle.h>
#include "bridge.h"

typedef void (^Choice)(SPUUserUpdateChoice);
enum { Idle, Waiting, Preparing, Aborted, Relaunching };

// Both scheduled and manual checks use this driver. Automatic downloads are
// disabled. Hold the first Install reply, before Sparkle can stage an install
// on quit. A relaunch-only delegate would be too late.
@interface ODDriver : SPUStandardUserDriver <SPUUpdaterDelegate, NSMenuItemValidation>
@property(nonatomic, strong) SPUUpdater *updater;
@property(nonatomic, copy) Choice pending;
@property(nonatomic, copy) NSString *version;
@property(nonatomic) int32_t phase;
@end

static ODDriver *driver;
static bool (*reserveUpdate)(const char *);
static void (*cancelUpdate)(void);

@implementation ODDriver
- (void)check:(id)sender {
    [self.updater checkForUpdates];
}

- (BOOL)validateMenuItem:(NSMenuItem *)item {
    return self.phase == Idle && self.updater.canCheckForUpdates;
}

- (void)showUpdateFoundWithAppcastItem:(SUAppcastItem *)item
                                 state:(SPUUserUpdateState *)state reply:(Choice)reply {
    [super showUpdateFoundWithAppcastItem:item state:state reply:^(SPUUserUpdateChoice choice) {
        if (choice != SPUUserUpdateChoiceInstall) {
            reply(choice);
            return;
        }
        self.version = item.versionString;
        self.pending = reply;
        self.phase = Waiting;
    }];
}

- (void)showReadyToInstallAndRelaunch:(Choice)reply {
    if (self.phase != Preparing) {
        reply(SPUUserUpdateChoiceSkip);
        return;
    }
    [super showReadyToInstallAndRelaunch:^(SPUUserUpdateChoice choice) {
        if (choice == SPUUserUpdateChoiceInstall) {
            self.phase = Relaunching;
            reply(choice);
        } else {
            // At this point Dismiss schedules installation on quit. Skip cancels
            // this attempt without skipping the version in future checks.
            reply(SPUUserUpdateChoiceSkip);
            [self abort];
        }
    }];
}

- (void)abort {
    if (self.phase == Idle || self.phase == Aborted) return;
    self.pending = nil;
    cancelUpdate();
    self.phase = Aborted;
}

- (void)userDidCancelDownload:(SPUUpdater *)updater {
    [self abort];
}

- (void)updater:(SPUUpdater *)updater didAbortWithError:(NSError *)error {
    [self abort];
}

- (void)updaterWillRelaunchApplication:(SPUUpdater *)updater {
    self.phase = Relaunching;
}
@end

// The Blood window ticks this on the main thread. It first shows the reason
// for waiting and asks its own daemon to drain. Never trust a row count or EOF.
static int32_t step(bool cancel) {
    if (driver.phase == Aborted) {
        driver.phase = Idle;
        return Aborted;
    }
    if (driver.phase == Waiting && (cancel || reserveUpdate(driver.version.UTF8String))) {
        Choice reply = driver.pending;
        driver.pending = nil;
        driver.phase = cancel ? Aborted : Preparing;
        reply(cancel ? SPUUserUpdateChoiceDismiss : SPUUserUpdateChoiceInstall);
    }
    return driver.phase;
}

ODStartUpdates od_start_updates;
ODUpdateStep *od_start_updates(bool (*reserve)(const char *), void (*cancel)(void)) {
    NSBundle *bundle = NSBundle.mainBundle;
    NSMenu *menu = NSApp.mainMenu.itemArray.firstObject.submenu;
    NSMenuItem *check = [menu itemWithTitle:@"Check for Updates…"];
    if (!check || !NSThread.isMainThread || driver ||
        ![bundle objectForInfoDictionaryKey:@"SUPublicEDKey"]) return NULL;
    reserveUpdate = reserve;
    cancelUpdate = cancel;
    driver = [[ODDriver alloc] initWithHostBundle:bundle delegate:nil];
    driver.updater = [[SPUUpdater alloc] initWithHostBundle:bundle applicationBundle:bundle
                                                userDriver:driver delegate:driver];
    NSError *error = nil;
    if (![driver.updater startUpdater:&error]) {
        driver.updater = nil;
        return NULL;
    }
    check.target = driver;
    check.action = @selector(check:);
    check.enabled = YES;
    return step;
}
