#import "MacWSWorkspaceReopen.h"
#import "../../include/macws_application_identity.h"
#import "../../include/macws_intel_open.h"
#import <objc/message.h>
#include "../../include/macws_host_protocol.h"
#include "../../include/macws_stream_protocol.h"
#include <dlfcn.h>
#include <mach/machine.h>
#include <sys/socket.h>
#include <sys/un.h>

// The library builds against the iOS SDK. Send the public AppKit messages
// only in an existing macOS workspace, without linking AppKit into daemons.
@protocol MacWSOpenOptions <NSObject>
- (BOOL)activates;
- (BOOL)hides;
- (BOOL)hidesOthers;
- (BOOL)isForPrinting;
- (BOOL)createsNewApplicationInstance;
- (BOOL)requiresUniversalLinks;
- (cpu_type_t)architecture;
- (NSArray *)arguments;
- (NSDictionary *)environment;
- (id)appleEvent;
@end

@protocol MacWSOpenWorkspace <NSObject>
- (NSArray *)runningApplications;
- (id)frontmostApplication;
@end

typedef void (^MacWSOpenReply)(id, NSError *);
typedef void (*MacWSOpenIMP)(id, SEL, NSURL *, id, MacWSOpenReply);
static MacWSOpenIMP originalOpen;

static BOOL MacWSOrdinaryReopen(NSURL *url, id options) {
    id<MacWSOpenOptions> config = options;
    if (!url.isFileURL || url.baseURL || url.host.length || url.user || url.password ||
        url.port || url.query || url.fragment || ![url.pathExtension.lowercaseString isEqual:@"app"] ||
        ![config isKindOfClass:objc_lookUpClass("NSWorkspaceOpenConfiguration")]) return NO;
    return config.activates && !config.hides && !config.hidesOthers && !config.isForPrinting &&
        !config.createsNewApplicationInstance && !config.requiresUniversalLinks &&
        config.architecture == CPU_TYPE_ANY && !config.arguments.count &&
        !config.environment.count && !config.appleEvent;
}

// Ventura 13.4 reported exactly this chain for a registered, live editor.
// Do not retry a timeout, a denial, a launch failure or an arbitrary -600
// buried inside another error. An original result always owns the request.
static BOOL MacWSMissingReopenEndpoint(NSError *error) {
    // Use the actual loaded Foundation. An iOS deployment-target test here
    // introduced a missing compiler-rt import in both guest library slices.
    NSString *const *key = (NSString *const *)dlsym(RTLD_DEFAULT, "NSMultipleUnderlyingErrorsKey");
    if (!key || !*key || error.userInfo[*key]) return NO;
    if ([error.domain isEqual:NSCocoaErrorDomain] && error.code == NSFileReadUnknownError)
        error = error.userInfo[NSUnderlyingErrorKey];
    return [error isKindOfClass:[NSError class]] && [error.domain isEqual:NSOSStatusErrorDomain] &&
        error.code == -600 && !error.userInfo[NSUnderlyingErrorKey] && !error.userInfo[*key];
}

// Ventura's normal open reached this precise, pre-execution transport
// failure on the M2. Never replay an ambiguous, refused or timed-out open.
static BOOL MacWSUnsupportedLaunchAttribute(NSError *error) {
    NSString *const *key = (NSString *const *)dlsym(RTLD_DEFAULT, "NSMultipleUnderlyingErrorsKey");
    if (!key || !*key || ![error.domain isEqual:NSCocoaErrorDomain] ||
        error.code != NSFileReadUnknownError || error.userInfo[*key]) return NO;
    NSError *request = error.userInfo[NSUnderlyingErrorKey];
    if (![request isKindOfClass:NSError.class] ||
        ![request.domain isEqual:@"RBSRequestErrorDomain"] || request.code != 5 ||
        request.userInfo[*key]) return NO;
    NSError *attribute = request.userInfo[NSUnderlyingErrorKey];
    return [attribute isKindOfClass:NSError.class] &&
        [attribute.domain isEqual:@"RBSAssertionErrorDomain"] && attribute.code == 2 &&
        !attribute.userInfo[NSUnderlyingErrorKey] && !attribute.userInfo[*key] &&
        [attribute.localizedFailureReason isEqual:@"Could not find attribute name in domain plist"];
}

BOOL MacWSOpenFinderIntelBundle(NSURL *url) {
    return MacWSOpenIntelUserBundle(url) != 0;
}

static id OpenIntelApplication(NSURL *url) {
    pid_t pid = MacWSOpenIntelUserBundle(url);
    if (pid <= 1) return nil;
    MacWSApplicationTarget target = {};
    if (MacWSReadApplicationTarget(url, &target)) return nil;
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    Class cls = objc_lookUpClass("NSRunningApplication");
    SEL sel = sel_registerName("runningApplicationWithProcessIdentifier:");
    if (owner.uid != 501 || ![cls respondsToSelector:sel]) return nil;
    id result = ((id (*)(id, SEL, pid_t))objc_msgSend)(cls, sel, pid);
    return MacWSApplicationMatches(&target, pid, result) &&
        MacWSRunningOwner(&target, owner) ? result : nil;
}

static uint64_t ReadPresentation(MacWSProcessGeneration owner, BOOL requireFocus) {
    char path[PATH_MAX];
    snprintf(path, sizeof(path), "/private/tmp/macws_window_metrics.%d.bin", owner.pid);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW_ANY);
    if (fd < 0) return 0;
    struct {
        MacWSWindowMetricsHeader header;
        MacWSWindowMetricsEntry entries[MACWS_STREAM_MAX_WINDOWS];
    } data;
    struct stat st;
    BOOL valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && MacWSPublishedByProcess(owner, &st) &&
        st.st_size >= (off_t)sizeof(data.header) && st.st_size <= (off_t)sizeof(data) &&
        read(fd, &data, st.st_size) == st.st_size &&
        MacWSWindowMetricsAreValid(&data.header, (size_t)st.st_size);
    close(fd);
    if (!valid) return 0;
    if (!requireFocus) return data.header.generation;
    uint32_t required = MacWSStreamWindowVisible | MacWSStreamWindowFocused;
    for (uint32_t i = 0; i < data.header.entryCount; ++i) {
        MacWSWindowMetricsEntry entry;
        if (MacWSWindowMetricsReadEntry(&data.header, (size_t)st.st_size, i, &entry) &&
            entry.windowID && (entry.flags & required) == required &&
            !(entry.flags & (MacWSStreamWindowTransient | MacWSStreamWindowMenuBar)))
            return data.header.generation;
    }
    return 0;
}

static BOOL SendReopen(const MacWSApplicationTarget *target, MacWSProcessGeneration owner) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    snprintf(address.sun_path, sizeof(address.sun_path), "/private/tmp/macws_app_input.%d.sock", owner.pid);
    struct stat st;
    if (lstat(address.sun_path, &st) || !S_ISSOCK(st.st_mode) || (st.st_mode & 0777) != 0600 ||
        !MacWSPublishedByProcess(owner, &st)) return NO;
    int fd = socket(AF_UNIX, SOCK_DGRAM, 0);
    if (fd < 0) return NO;
    MacWSInputRecord message = {
        .magic = MACWS_INPUT_MAGIC,
        .version = MacWSInputWireVersionForKind(MacWSInputKindReopenApplication),
        .kind = MacWSInputKindReopenApplication, .targetPID = owner.pid,
        .frameWidth = 1, .frameHeight = 1,
    };
    struct stat current;
    BOOL sent = !connect(fd, (const struct sockaddr *)&address, sizeof(address)) &&
        !lstat(address.sun_path, &current) && current.st_dev == st.st_dev &&
        current.st_ino == st.st_ino && MacWSRunningOwner(target, owner) &&
        send(fd, &message, sizeof(message), MSG_DONTWAIT) == sizeof(message);
    close(fd);
    return sent;
}

// Snapshot the existing instance only. The adapter cannot start a program,
// replace a document handler or select a different installation by bundle ID.
static id ReopenExisting(id<MacWSOpenWorkspace> workspace, NSURL *url, struct timeval started) {
    MacWSApplicationTarget target = {};
    if (MacWSReadApplicationTarget(url, &target)) return nil;
    id<MacWSRunningApplicationRecord> found = nil;
    for (id<MacWSRunningApplicationRecord> app in workspace.runningApplications) {
        if (!MacWSApplicationMatches(&target, app.processIdentifier, app)) continue;
        if (found) return nil;
        found = app;
    }
    if (!found || found.processIdentifier == getpid()) return nil;
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(found.processIdentifier);
    if (owner.uid != geteuid() || owner.seconds > (uint64_t)started.tv_sec ||
        (owner.seconds == (uint64_t)started.tv_sec && owner.micros > (uint64_t)started.tv_usec) ||
        !MacWSRunningOwner(&target, owner)) return nil;
    uint64_t before = ReadPresentation(owner, NO);
    if (!before || !SendReopen(&target, owner)) return nil;

    // AppKit completes the reopen on its own main queue. Poll only on this
    // failed open's worker. The input endpoint forces a publication even
    // when the focused window did not change. Never resend the event.
    for (unsigned i = 0; i < 40; ++i) {
        usleep(50000);
        if (!MacWSSameProcess(owner, MacWSReadProcessGeneration(owner.pid))) break;
        if (ReadPresentation(owner, YES) <= before) continue;
        id front = workspace.frontmostApplication;
        if ([front isEqual:found] && MacWSApplicationMatches(&target, owner.pid, front) &&
            MacWSRunningOwner(&target, owner)) return front;
    }
    return nil;
}

static void WorkspaceOpen(id workspace, SEL op, NSURL *url, id config, MacWSOpenReply reply) {
    struct timeval started;
    if (!reply || getuid() < 501 || geteuid() != getuid() ||
        !MacWSOrdinaryReopen(url, config) || gettimeofday(&started, NULL)) {
        originalOpen(workspace, op, url, config, reply);
        return;
    }
    __block BOOL delivered = NO;
    NSObject *guard = [NSObject new];
    originalOpen(workspace, op, url, config, ^(id app, NSError *error) {
        @synchronized (guard) {
            if (delivered) return;
            delivered = YES;
        }
        BOOL intel = !app && getuid() == 501 && [url.path hasPrefix:@MACWS_USER_APP_ROOT] &&
            MacWSUnsupportedLaunchAttribute(error);
        if (app || (!intel && !MacWSMissingReopenEndpoint(error))) {
            reply(app, error);
            return;
        }
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            @autoreleasepool {
                __block id result = nil;
                MacWSWithLocalApplication(url.path, ^int(NSURL *checked) {
                    result = intel ? OpenIntelApplication(checked)
                                   : ReopenExisting(workspace, checked, started);
                    return result ? 0 : 1;
                });
                reply(result, result ? nil : error);
            }
        });
    });
#if !__has_feature(objc_arc)
    [guard release];
#endif
}

void MacWSInstallWorkspaceReopen(Class cls) {
    if (!cls) return;
    @synchronized (cls) {
        if (originalOpen) return;
        SEL op = sel_registerName("openApplicationAtURL:configuration:completionHandler:");
        Method method = class_getInstanceMethod(cls, op);
        if (!method || method_getNumberOfArguments(method) != 5 ||
            method_getTypeEncoding(method)[0] != 'v') return;
        originalOpen = (MacWSOpenIMP)method_getImplementation(method);
        class_replaceMethod(cls, op, (IMP)WorkspaceOpen, method_getTypeEncoding(method));
    }
}
