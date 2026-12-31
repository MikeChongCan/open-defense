// Sparkle 2.11.2 submits Autoupdate as this one-shot launchd job. Its XPC
// launcher and the progress UI have different lifetimes. See SUInstallerLauncher.m.
#include <CoreFoundation/CoreFoundation.h>
#include <ServiceManagement/ServiceManagement.h>
#include <sys/types.h>
#include "bridge.h"

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static pid_t installer(CFStringRef domain)
{
    CFDictionaryRef job = SMJobCopyDictionary(domain, CFSTR("org.open-defense.desktop-sparkle-updater"));
    if (!job) return 0;
    CFNumberRef pid = CFDictionaryGetValue(job, CFSTR("PID"));
    int value = 0;
    bool valid = pid && CFGetTypeID(pid) == CFNumberGetTypeID() &&
                 CFNumberGetValue(pid, kCFNumberIntType, &value) && value > 1;
    CFRelease(job);
    return valid ? value : 0;
}

pid_t od_installer_pid(void)
{
    pid_t pid = installer(kSMDomainUserLaunchd);
    return pid ? pid : installer(kSMDomainSystemLaunchd);
}
#pragma clang diagnostic pop
