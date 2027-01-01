// Compiled only by scripts/bundle against the verified Sparkle framework.
#import <AppKit/AppKit.h>
#import <Sparkle/Sparkle.h>
#include "bridge.h"

typedef void (^Choice)(SPUUserUpdateChoice);
enum { Idle = 0, Preparing = 2, Aborted = 3, Relaunching = 4 };

@interface ODDriver : SPUStandardUserDriver <SPUUpdaterDelegate, NSMenuItemValidation>
@property(nonatomic, strong) SPUUpdater *updater;
@property(nonatomic) int32_t phase;
@end

static ODDriver *driver;
static int32_t (*stageUpdate)(void);
static pid_t (*liveInstaller)(void);
static void (*cancelUpdate)(void);

// This delegate callback is synchronous. Pump the native modal loop while
// existing sessions finish. Never block on a socket or return without a guard.
// Sparkle offers no cancellation reply at this boundary. An explicit quit here
// exits before it can submit an installer, leaving running sessions to drain.
static void waitForSessions(void) {
    for (;;) {
        int32_t result = stageUpdate();
        if (result == 1) return;
        NSAlert *alert = [NSAlert new];
        if (result < 0) {
            alert.messageText = @"Open Defense cannot prepare the update";
            alert.informativeText = @"Wait for any other installer to finish. Check the installation and the permissions of the private state folder.";
            [alert addButtonWithTitle:@"Retry"];
        } else {
            alert.messageText = @"Waiting for sessions to finish";
            alert.informativeText = @"Finish all sessions and stop any separately started daemon. The update will continue automatically.";
        }
        NSButton *quit = [alert addButtonWithTitle:@"Quit Without Updating"];
        quit.keyEquivalent = @"";
        NSTimer *timer = nil;
        if (result == 0) {
            timer = [NSTimer timerWithTimeInterval:0.25 repeats:YES block:^(NSTimer *tick) {
                if (NSApp.modalWindow == alert.window && stageUpdate() != 0) {
                    [tick invalidate];
                    [NSApp stopModalWithCode:NSModalResponseOK];
                }
            }];
            [NSRunLoop.mainRunLoop addTimer:timer forMode:NSModalPanelRunLoopMode];
        }
        NSModalResponse response = [alert runModal];
        [timer invalidate];
        [alert.window orderOut:nil];
        if (response == (result < 0 ? NSAlertSecondButtonReturn : NSAlertFirstButtonReturn)) {
            exit(EXIT_SUCCESS);
        }
    }
}

@implementation ODDriver
- (void)check:(id)sender {
    [self.updater checkForUpdates];
}

- (BOOL)validateMenuItem:(NSMenuItem *)item {
    return self.phase == Idle && self.updater.canCheckForUpdates;
}

// Sparkle 2.11.2 can install on host death as soon as its first installation
// stage completes, even before showReadyToInstallAndRelaunch. willExtract is
// the last callback after downloading and before it launches Autoupdate.
- (void)updater:(SPUUpdater *)updater willExtractUpdate:(SUAppcastItem *)item {
    [NSNotificationCenter.defaultCenter postNotificationName:@"ODUpdaterWillStage" object:self];
    waitForSessions();
    self.phase = Preparing;
}

- (void)abort {
    if (self.phase == Idle || self.phase == Aborted) return;
    cancelUpdate();
    self.phase = Aborted;
}

- (void)showReadyToInstallAndRelaunch:(Choice)reply {
    if (self.phase != Preparing || !liveInstaller()) {
        reply(SPUUserUpdateChoiceSkip);
        [self abort];
        NSAlert *alert = [NSAlert new];
        alert.messageText = @"Open Defense could not verify the installer";
        alert.informativeText = @"The update was cancelled. Choose Check for Updates… to try again.";
        [alert runModal];
        return;
    }
    [super showReadyToInstallAndRelaunch:^(SPUUserUpdateChoice choice) {
        if (choice == SPUUserUpdateChoiceInstall && liveInstaller()) {
            self.phase = Relaunching;
            reply(choice);
        } else {
            // Dismiss would install on quit. Skip cancels this staged attempt.
            reply(SPUUserUpdateChoiceSkip);
            [self abort];
        }
    }];
}

- (BOOL)updaterShouldRelaunchApplication:(SPUUpdater *)updater {
    if (self.phase != Preparing && self.phase != Relaunching) return NO;
    if (liveInstaller() > 0) return YES;
    // A veto can end the update cycle without an error callback.
    [self abort];
    return NO;
}

- (void)updater:(SPUUpdater *)updater didAbortWithError:(NSError *)error {
    [self abort];
}

- (void)updaterWillRelaunchApplication:(SPUUpdater *)updater {
    self.phase = Relaunching;
}
@end

static int32_t step(void) {
    int32_t phase = driver.phase;
    if (phase == Aborted) driver.phase = Idle;
    return phase;
}

static BOOL startSparkle(NSBundle *bundle, NSError **error) {
    driver = [[ODDriver alloc] initWithHostBundle:bundle delegate:nil];
    driver.updater = [[SPUUpdater alloc] initWithHostBundle:bundle applicationBundle:bundle
                                                userDriver:driver delegate:driver];
    if ([driver.updater startUpdater:error]) return YES;
    driver.updater = nil;
    return NO;
}

ODStartUpdates od_start_updates;
ODUpdateStep *od_start_updates(int32_t (*stage)(void), pid_t (*installer)(void), void (*cancel)(void)) {
    NSBundle *bundle = NSBundle.mainBundle;
    NSMenu *menu = NSApp.mainMenu.itemArray.firstObject.submenu;
    NSMenuItem *check = [menu itemWithTitle:@"Check for Updates…"];
    if (!check || !NSThread.isMainThread || driver ||
        ![bundle objectForInfoDictionaryKey:@"SUPublicEDKey"]) return NULL;
    stageUpdate = stage;
    liveInstaller = installer;
    cancelUpdate = cancel;
    NSError *error = nil;
    if (!startSparkle(bundle, &error)) return NULL;
    check.target = driver;
    check.action = @selector(check:);
    check.enabled = YES;
    return step;
}
