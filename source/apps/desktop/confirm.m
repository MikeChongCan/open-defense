#import <AppKit/AppKit.h>
#import <LocalAuthentication/LocalAuthentication.h>
#include <stdbool.h>
#include <stdint.h>

bool od_confirm(int32_t agent, int32_t mode) {
    if (![NSThread isMainThread] || (agent != 1 && agent != 2) || (mode != 0 && mode != 1)) {
        return false;
    }

    @autoreleasepool {
        NSString *name = agent == 1 ? @"Claude Code" : @"Codex";
        NSString *network = mode == 0 ? @"offline" : @"provider-only network";
        NSString *reason = [NSString stringWithFormat:@"set the network policy for %@ to %@",
                                                       name, network];
        NSString *change = [NSString stringWithFormat:
            @"Set %@ to %@.\n\nWeaker login. This agent can read and send its own private-home token.",
            name, network];

        LAContext *context = [[LAContext alloc] init];
        context.touchIDAuthenticationAllowableReuseDuration = 0;
        if (![context canEvaluatePolicy:LAPolicyDeviceOwnerAuthentication error:nil]) {
            return false;
        }

        NSApplication *app = [NSApplication sharedApplication];
        if (![app setActivationPolicy:NSApplicationActivationPolicyAccessory]) {
            return false;
        }
        [app activate];

        NSAlert *alert = [[NSAlert alloc] init];
        alert.messageText = @"Confirm policy change";
        alert.informativeText = change;
        [alert addButtonWithTitle:@"Cancel"];
        [alert addButtonWithTitle:@"Authenticate"];
        if ([alert runModal] != NSAlertSecondButtonReturn) {
            return false;
        }

        dispatch_semaphore_t finished = dispatch_semaphore_create(0);
        __block bool approved = false;
        [context evaluatePolicy:LAPolicyDeviceOwnerAuthentication
                localizedReason:reason
                          reply:^(BOOL success, NSError *error) {
            approved = success && error == nil;
            dispatch_semaphore_signal(finished);
        }];
        long timedOut = dispatch_semaphore_wait(finished, dispatch_time(DISPATCH_TIME_NOW, 120 * NSEC_PER_SEC));
        [context invalidate];
        return timedOut == 0 && approved;
    }
}
