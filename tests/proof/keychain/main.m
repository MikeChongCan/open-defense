#import <Foundation/Foundation.h>
#import <LocalAuthentication/LocalAuthentication.h>
#import <Security/Security.h>
#import <mach-o/dyld.h>
#import <pwd.h>
#import <signal.h>
#import <unistd.h>

static NSString *const MarkerService = @"org.open-defense.proof.keychain.marker";
static volatile sig_atomic_t interrupted;

enum { ProbeVisible = 10, ProbeHidden = 11, ProbeUnknown = 12 };

static void interruptRun(int signalNumber) {
    interrupted = signalNumber;
}

static BOOL disableLegacyInteraction(void) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    return SecKeychainSetUserInteractionAllowed(false) == errSecSuccess;
#pragma clang diagnostic pop
}

static OSStatus openLoginKeychain(SecKeychainRef *keychain) {
    struct passwd *account = getpwuid(getuid());
    if (!account || !account->pw_dir) {
        return errSecNotAvailable;
    }
    NSString *home = [NSString stringWithUTF8String:account->pw_dir];
    NSString *path = [home stringByAppendingPathComponent:@"Library/Keychains/login.keychain-db"];
    if (!path) {
        return errSecNotAvailable;
    }
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    return SecKeychainOpen(path.fileSystemRepresentation, keychain);
#pragma clang diagnostic pop
}

static NSMutableDictionary *markerQuery(NSString *uuid, BOOL dataProtection) {
    NSMutableDictionary *query = [@{
        (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
        (__bridge id)kSecAttrService: MarkerService,
        (__bridge id)kSecAttrAccount: uuid,
    } mutableCopy];
    if (dataProtection) {
        query[(__bridge id)kSecUseDataProtectionKeychain] = @YES;
        LAContext *context = [[LAContext alloc] init];
        context.interactionNotAllowed = YES;
        query[(__bridge id)kSecUseAuthenticationContext] = context;
        query[(__bridge id)kSecAttrSynchronizable] = @NO;
    }
    return query;
}

static OSStatus readMarker(NSMutableDictionary *query) {
    query[(__bridge id)kSecMatchLimit] = (__bridge id)kSecMatchLimitOne;
    query[(__bridge id)kSecReturnData] = @YES;
    CFTypeRef data = NULL;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &data);
    NSData *value = CFBridgingRelease(data);
    if (status == errSecSuccess &&
        ![value isEqual:[@"test marker" dataUsingEncoding:NSUTF8StringEncoding]]) {
        return errSecDecode;
    }
    return status;
}

static OSStatus checkMarker(NSString *uuid, BOOL dataProtection) {
    NSMutableDictionary *query = markerQuery(uuid, dataProtection);
    if (!dataProtection) {
        SecKeychainRef login = NULL;
        OSStatus status = openLoginKeychain(&login);
        if (status != errSecSuccess) {
            return status;
        }
        query[(__bridge id)kSecMatchSearchList] = @[CFBridgingRelease(login)];
    }
    return readMarker(query);
}

static int probe(NSString *store) {
    BOOL dataProtection = [store isEqualToString:@"data-protection"];
    if (!dataProtection && ![store isEqualToString:@"login"]) {
        return ProbeUnknown;
    }
    char input[38];
    if (!fgets(input, sizeof(input), stdin) || strlen(input) != 37 || input[36] != '\n') {
        return ProbeUnknown;
    }
    input[36] = '\0';
    NSString *uuid = [NSString stringWithUTF8String:input];
    if (!uuid || ![uuid isEqualToString:[[NSUUID alloc] initWithUUIDString:uuid].UUIDString]) {
        return ProbeUnknown;
    }
    OSStatus status = checkMarker(uuid, dataProtection);
    printf("%s probe status=%d\n", store.UTF8String, (int)status);
    if (status == errSecSuccess) {
        return ProbeVisible;
    }
    if (status == errSecItemNotFound || status == errSecNoAccessForItem) {
        return ProbeHidden;
    }
    return ProbeUnknown;
}

static int runProbe(NSArray<NSString *> *runner, NSString *executable, NSString *store, NSString *uuid) {
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:runner.firstObject];
    NSMutableArray *args = [runner mutableCopy];
    [args removeObjectAtIndex:0];
    [args addObjectsFromArray:@[executable, @"--probe", store]];
    task.arguments = args;
    task.environment = @{@"PATH": @"/usr/bin:/bin"};
    NSPipe *input = [NSPipe pipe];
    task.standardInput = input;
    if (![task launchAndReturnError:NULL]) {
        return ProbeUnknown;
    }
    NSData *message = [[uuid stringByAppendingString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding];
    BOOL sent = [input.fileHandleForWriting writeData:message error:NULL];
    [input.fileHandleForWriting closeFile];
    [task waitUntilExit];
    if (!sent || task.terminationReason != NSTaskTerminationReasonExit) {
        return ProbeUnknown;
    }
    return task.terminationStatus;
}

static int proof(BOOL dataProtection, NSArray<NSString *> *runner, NSString *executable) {
    NSString *store = dataProtection ? @"data-protection" : @"login";
    NSString *uuid = NSUUID.UUID.UUIDString;
    NSMutableDictionary *scope = markerQuery(uuid, dataProtection);
    NSMutableDictionary *add = [scope mutableCopy];
    add[(__bridge id)kSecValueData] = [@"test marker" dataUsingEncoding:NSUTF8StringEncoding];
    if (!dataProtection) {
        SecKeychainRef login = NULL;
        OSStatus status = openLoginKeychain(&login);
        if (status != errSecSuccess) {
            printf("%s setup unavailable status=%d\n", store.UTF8String, (int)status);
            return 2;
        }
        id keychain = CFBridgingRelease(login);
        scope[(__bridge id)kSecMatchSearchList] = @[keychain];
        add[(__bridge id)kSecUseKeychain] = keychain;
    }

    OSStatus status = SecItemAdd((__bridge CFDictionaryRef)add, NULL);
    if (status != errSecSuccess) {
        printf("%s setup unavailable status=%d\n", store.UTF8String, (int)status);
        return 2;
    }

    int result = 2;
    @try {
        OSStatus before = checkMarker(uuid, dataProtection);
        printf("%s outside-before status=%d\n", store.UTF8String, (int)before);
        fflush(stdout);
        if (before == errSecSuccess && runner && !interrupted) {
            int inside = runProbe(runner, executable, store, uuid);
            OSStatus after = checkMarker(uuid, dataProtection);
            printf("%s outside-after status=%d\n", store.UTF8String, (int)after);
            if (after == errSecSuccess && !interrupted) {
                if (inside == ProbeVisible) {
                    result = 1;
                } else if (inside == ProbeHidden) {
                    result = 0;
                }
            }
        }
        printf("%s result=%s\n", store.UTF8String,
               result == 0 ? "observed-denial" : result == 1 ? "visible" : "unknown");
    } @finally {
        OSStatus cleanup = SecItemDelete((__bridge CFDictionaryRef)scope);
        if (cleanup != errSecSuccess) {
            fprintf(stderr, "%s cleanup failed status=%d marker=%s\n",
                    store.UTF8String, (int)cleanup, uuid.UTF8String);
            result = 2;
        } else {
            printf("%s cleanup=ok\n", store.UTF8String);
        }
    }
    return result;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (!disableLegacyInteraction()) {
            fputs("Noninteractive Keychain setup unavailable.\n", stderr);
            return 2;
        }
        if (argc == 3 && strcmp(argv[1], "--probe") == 0) {
            return probe([NSString stringWithUTF8String:argv[2]]);
        }

        NSArray<NSString *> *runner = nil;
        NSString *executable = nil;
        if (argc != 1) {
            if (argc < 3 || strcmp(argv[1], "--") != 0 || argv[2][0] != '/') {
                fputs("Usage: keychain-proof [-- /absolute/path/to/runner [arg ...]]\n", stderr);
                return 2;
            }
            char path[PATH_MAX];
            char resolved[PATH_MAX];
            uint32_t length = sizeof(path);
            if (_NSGetExecutablePath(path, &length) != 0 || !realpath(path, resolved)) {
                return 2;
            }
            executable = [[NSFileManager defaultManager] stringWithFileSystemRepresentation:resolved
                                                                                     length:strlen(resolved)];
            if (!executable) {
                return 2;
            }
            NSArray<NSString *> *arguments = NSProcessInfo.processInfo.arguments;
            runner = [arguments subarrayWithRange:NSMakeRange(2, arguments.count - 2)];
        }

        signal(SIGPIPE, SIG_IGN);
        signal(SIGINT, interruptRun);
        signal(SIGTERM, interruptRun);
        int login = proof(NO, runner, executable);
        int dataProtection = interrupted ? 2 : proof(YES, runner, executable);
        if (interrupted) {
            return 2;
        }
        if (login == 1 || dataProtection == 1) {
            return 1;
        }
        return login == 0 && dataProtection == 0 ? 0 : 2;
    }
}
