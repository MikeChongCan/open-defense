#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <mach/message.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/socket.h>
#include <sys/un.h>

static NSDictionary *signing_info(SecCodeRef code) {
    CFDictionaryRef info = NULL;
    if (SecCodeCopySigningInformation(code, kSecCSSigningInformation | kSecCSDynamicInformation,
                                      &info) != errSecSuccess) {
        return nil;
    }
    return CFBridgingRelease(info);
}

static bool trusted_code(SecCodeRef code, NSDictionary *info, NSString *expression) {
    NSNumber *flags = info[(__bridge NSString *)kSecCodeInfoFlags];
    NSNumber *status = info[(__bridge NSString *)kSecCodeInfoStatus];
    NSDictionary *entitlements = info[(__bridge NSString *)kSecCodeInfoEntitlementsDict];
    if (![flags isKindOfClass:NSNumber.class] ||
        !(flags.unsignedIntValue & kSecCodeSignatureRuntime) ||
        ![status isKindOfClass:NSNumber.class] ||
        !(status.unsignedIntValue & kSecCodeStatusValid) ||
        (status.unsignedIntValue & kSecCodeStatusDebugged) ||
        (entitlements && ![entitlements isKindOfClass:NSDictionary.class])) {
        return false;
    }

    for (NSString *key in @[@"com.apple.security.get-task-allow", @"get-task-allow",
                            @"com.apple.security.cs.disable-library-validation",
                            @"com.apple.security.cs.allow-dyld-environment-variables"]) {
        id value = entitlements[key];
        if (value && value != (__bridge id)kCFBooleanFalse) {
            return false;
        }
    }

    SecRequirementRef requirement = NULL;
    if (SecRequirementCreateWithString((__bridge CFStringRef)expression, kSecCSDefaultFlags,
                                       &requirement) != errSecSuccess) {
        return false;
    }
    bool valid = SecCodeCheckValidity(code, kSecCSDefaultFlags, requirement) == errSecSuccess;
    CFRelease(requirement);
    return valid;
}

bool od_is_desktop(int32_t fd) {
    @autoreleasepool {
        audit_token_t token = {0};
        socklen_t size = sizeof(token);
        if (getsockopt(fd, SOL_LOCAL, LOCAL_PEERTOKEN, &token, &size) != 0 ||
            size != sizeof(token)) {
            return false;
        }

        SecCodeRef daemon = NULL;
        if (SecCodeCopySelf(kSecCSDefaultFlags, &daemon) != errSecSuccess) {
            return false;
        }
        NSDictionary *daemonInfo = signing_info(daemon);
        NSString *team = daemonInfo[(__bridge NSString *)kSecCodeInfoTeamIdentifier];
        NSCharacterSet *invalidTeamCharacters =
            [[NSCharacterSet characterSetWithCharactersInString:@"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"]
                invertedSet];
        if (![team isKindOfClass:NSString.class] || team.length != 10 ||
            [team rangeOfCharacterFromSet:invalidTeamCharacters].location != NSNotFound) {
            CFRelease(daemon);
            return false;
        }

        // Require the same Team ID in both authenticated Developer ID Application certificates.
        NSString *developerID = [NSString stringWithFormat:
            @"anchor apple generic"
             " and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
             " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
             " and certificate leaf[subject.OU] = \"%@\"", team];
        bool trustedDaemon = trusted_code(daemon, daemonInfo, developerID);
        CFRelease(daemon);
        if (!trustedDaemon) {
            return false;
        }

        NSDictionary *attributes = @{
            (__bridge NSString *)kSecGuestAttributeAudit : [NSData dataWithBytes:&token length:size]
        };
        SecCodeRef peer = NULL;
        if (SecCodeCopyGuestWithAttributes(NULL, (__bridge CFDictionaryRef)attributes,
                                          kSecCSDefaultFlags, &peer) != errSecSuccess) {
            return false;
        }
        NSString *desktop = [developerID stringByAppendingString:
            @" and identifier \"org.open-defense.desktop\""];
        bool trustedPeer = trusted_code(peer, signing_info(peer), desktop);
        CFRelease(peer);
        return trustedPeer;
    }
}
