#import <AppKit/AppKit.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdbool.h>

static NSTask *daemonTask, *reviewTask;
static NSFileHandle *controller;
int32_t od_daemon_control(int32_t action);

static NSString *executable(void) {
    char path[PATH_MAX], resolved[PATH_MAX];
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) || !realpath(path, resolved)) return nil;
    return [NSString stringWithUTF8String:resolved];
}

static NSString *daemonPath(void) {
    return [executable().stringByDeletingLastPathComponent stringByAppendingPathComponent:@"open-defense-daemon"];
}

bool od_bundled(void) {
    @autoreleasepool {
        return [NSBundle.mainBundle.bundleIdentifier isEqualToString:@"org.open-defense.desktop"] &&
               [NSBundle.mainBundle.bundlePath.pathExtension isEqualToString:@"app"];
    }
}

// Keep the command visible even when the build has no verification key.
// Hardened runtime cannot load ad-hoc libraries without a matching Team ID.
bool od_update_menu(void) {
    @autoreleasepool {
        NSMenu *menu = NSApp.mainMenu.itemArray.firstObject.submenu;
        if (!menu || !NSThread.isMainThread) return false;
        NSMenuItem *check = [[NSMenuItem alloc] initWithTitle:@"Check for Updates…"
                                                       action:NULL keyEquivalent:@""];
        check.enabled = NO;
        [menu insertItem:[NSMenuItem separatorItem] atIndex:0];
        [menu insertItem:check atIndex:0];
        // Sparkle calls willExtract synchronously. Close only our own control
        // pipe at that boundary, before the installer can run on app exit.
        [NSNotificationCenter.defaultCenter addObserverForName:@"ODUpdaterWillStage" object:nil
            queue:nil usingBlock:^(NSNotification *notification) {
                (void)notification;
                od_daemon_control(2);
            }];
        return [NSBundle.mainBundle objectForInfoDictionaryKey:@"SUPublicEDKey"] != nil;
    }
}

int32_t od_daemon_path(uint8_t *buffer, size_t count) {
    @autoreleasepool {
        NSData *path = [daemonPath() dataUsingEncoding:NSUTF8StringEncoding];
        if (!path.length || path.length > count) return 0;
        memcpy(buffer, path.bytes, path.length);
        return (int32_t)path.length;
    }
}

bool od_light(void) {
    @autoreleasepool {
        NSString *name = [NSApp.effectiveAppearance bestMatchFromAppearancesWithNames:
                          @[NSAppearanceNameAqua, NSAppearanceNameDarkAqua]];
        return [name isEqualToString:NSAppearanceNameAqua];
    }
}

bool od_copy_command(const uint8_t *bytes, size_t count) {
    @autoreleasepool {
        NSString *command = [[NSString alloc] initWithBytes:bytes length:count encoding:NSUTF8StringEncoding];
        if (!command.length) return false;
        NSPasteboard *board = NSPasteboard.generalPasteboard;
        [board clearContents];
        return [board setString:command forType:NSPasteboardTypeString];
    }
}

static NSTask *launch(NSString *path, NSString *argument, NSPipe *input) {
    if (!path) return nil;
    NSMutableDictionary *env = [@{@"PATH": @"/usr/bin:/bin"} mutableCopy];
    for (NSString *name in @[@"HOME", @"OD_STATE", @"OD_CLAUDE", @"OD_CODEX"]) {
        const char *value = getenv(name.UTF8String);
        if (value) {
            NSString *text = [NSString stringWithUTF8String:value];
            if (!text) return nil;
            env[name] = text;
        }
    }
    NSTask *task = [NSTask new];
    task.executableURL = [NSURL fileURLWithPath:path];
    task.arguments = @[argument];
    task.environment = env;
    task.standardInput = input ? (id)input : NSFileHandle.fileHandleWithNullDevice;
    task.standardOutput = NSFileHandle.fileHandleWithNullDevice;
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    return [task launchAndReturnError:NULL] ? task : nil;
}

// Only close the writer that belongs to our own child. Never signal a PID.
int32_t od_daemon_control(int32_t action) {
    @autoreleasepool {
        if (action == 2 || !daemonTask.running) {
            [controller closeAndReturnError:NULL];
            controller = nil;
        }
        if (action == 1 && !daemonTask.running && od_bundled()) {
            NSPipe *pipe = [NSPipe pipe];
            daemonTask = launch(daemonPath(), @"--managed", pipe);
            if (daemonTask) controller = pipe.fileHandleForWriting;
        }
        return !daemonTask.running ? 0 : controller ? 1 : 2;
    }
}

// Use the existing signed --review entry point on a separate connection.
// Neither authentication nor a slow daemon can block the main window.
int32_t od_review_control(bool start) {
    @autoreleasepool {
        if (start && !reviewTask.running) {
            reviewTask = launch(executable(), @"--review", nil);
            if (!reviewTask) return 3;
        }
        if (!reviewTask) return 0;
        if (reviewTask.running) return 1;
        bool applied = reviewTask.terminationReason == NSTaskTerminationReasonExit && reviewTask.terminationStatus == 0;
        reviewTask = nil;
        return applied ? 2 : 3;
    }
}
