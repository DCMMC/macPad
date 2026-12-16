#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>
#import <dlfcn.h>
#include <unistd.h>
#include <pthread.h>
#include <stdint.h>
#import "MacWSWebContent.h"
#include "../include/macws_application_identity.h"
#include "../include/macws_session_result.h"

static NSString *const MacWSWebCheckURL = @"https://example.com/";

// Load WebKit only for these explicit tests. macwsworkspacectl is also
// used during bootstrap, before a WebKit process could be activated.
@interface MacWSWebCheck : NSObject <WKNavigationDelegate>
@property(nonatomic, copy) NSString *phase;
@property(nonatomic, copy) NSString *lastPhase;
@property(nonatomic) NSInteger code;
@property(nonatomic) NSInteger status;
@property(nonatomic) BOOL online;
@property(nonatomic) BOOL finished;
@end

// Require contrast in the actual WebKit snapshot as well as the DOM check.
// A running process, an empty backing store or uniform white pixels fail.
static BOOL HasPageContrast(NSImage *image) {
    CGImageRef pixels = [image CGImageForProposedRect:NULL context:nil hints:nil];
    if (!pixels || !CGImageGetWidth(pixels) || !CGImageGetHeight(pixels)) return NO;
    uint8_t sample[160 * 100];
    CGColorSpaceRef gray = CGColorSpaceCreateDeviceGray();
    if (!gray) return NO;
    CGContextRef context = CGBitmapContextCreate(sample, 160, 100, 8, 160, gray, (CGBitmapInfo)kCGImageAlphaNone);
    CGColorSpaceRelease(gray);
    if (!context) return NO;
    memset(sample, 255, sizeof(sample));
    CGContextDrawImage(context, CGRectMake(0, 0, 160, 100), pixels);
    CGContextRelease(context);
    unsigned low = 255, high = 0;
    for (size_t i = 0; i < sizeof(sample); ++i) {
        low = MIN(low, sample[i]);
        high = MAX(high, sample[i]);
    }
    return high - low >= 32;
}

@implementation MacWSWebCheck
- (void)finish:(NSString *)phase code:(NSInteger)code {
    if (_finished) return;
    self.lastPhase = self.phase;
    self.phase = phase;
    _code = code;
    _finished = YES;
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)view {
    (void)view;
    [self finish:@"process-terminated" code:0];
}
- (void)webView:(WKWebView *)view didFailProvisionalNavigation:(WKNavigation *)navigation
      withError:(NSError *)error {
    (void)view; (void)navigation;
    [self finish:@"provisional-error" code:error.code];
}
- (void)webView:(WKWebView *)view didFailNavigation:(WKNavigation *)navigation
      withError:(NSError *)error {
    (void)view; (void)navigation;
    [self finish:@"navigation-error" code:error.code];
}
- (void)webView:(WKWebView *)view decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))handler {
    (void)view;
    NSString *expected = _online ? MacWSWebCheckURL : @"about:blank";
    BOOL valid = !_finished && [action.request.URL.absoluteString isEqual:expected];
    if (!valid) [self finish:@"unexpected-url" code:0];
    handler(valid ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)view didStartProvisionalNavigation:(WKNavigation *)navigation {
    (void)view; (void)navigation;
    if (_finished) return;
    _status = 0;
    self.phase = @"provisional";
}
- (void)webView:(WKWebView *)view didReceiveServerRedirectForProvisionalNavigation:(WKNavigation *)navigation {
    (void)navigation;
    [self finish:@"redirect" code:0];
    [view stopLoading];
}
- (void)webView:(WKWebView *)view decidePolicyForNavigationResponse:(WKNavigationResponse *)navigation
    decisionHandler:(void (^)(WKNavigationResponsePolicy))handler {
    (void)view;
    if (!_finished && _online) {
        NSURLResponse *response = navigation.response;
        _status = [response isKindOfClass:NSHTTPURLResponse.class]
            ? ((NSHTTPURLResponse *)response).statusCode : 0;
        if (!navigation.isForMainFrame || !navigation.canShowMIMEType || _status != 200 ||
                ![response.URL.absoluteString isEqualToString:MacWSWebCheckURL]) {
            [self finish:@"unexpected-response" code:0];
        } else {
            self.phase = @"response";
        }
    }
    handler(_finished ? WKNavigationResponsePolicyCancel : WKNavigationResponsePolicyAllow);
}
- (void)webView:(WKWebView *)view didCommitNavigation:(WKNavigation *)navigation {
    (void)view; (void)navigation;
    if (!_finished) self.phase = @"commit";
}
- (void)webView:(WKWebView *)view didFinishNavigation:(WKNavigation *)navigation {
    (void)navigation;
    if (_finished) return;
    if (_online && (_status != 200 || ![view.URL.absoluteString isEqualToString:MacWSWebCheckURL])) {
        [self finish:@"unexpected-document" code:0];
        return;
    }
    self.phase = @"document";
    // Exercise layout, a real DOM event and the async reply, with no script
    // taken from a caller or run against user content. Never log page data.
    NSString *script = _online
        ? @"document.title === 'Example Domain' && document.body.innerText.toLowerCase().includes('documentation') && document.body.offsetHeight > 0 && document.body.offsetWidth > 0"
        : @"(() => { const b = document.querySelector('button'); if (!b || !b.offsetWidth) return false; b.click(); return b.textContent === 'clicked'; })()";
    __weak typeof(self) weak = self;
    [view evaluateJavaScript:script completionHandler:^(id result, NSError *error) {
        MacWSWebCheck *check = weak;
        if (!check || check.finished) return;
        if (error || ![result isEqual:@YES]) {
            [check finish:@"dom-error" code:error.code];
            return;
        }
        check.phase = @"snapshot";
        [view takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *image, NSError *fault) {
            BOOL ok = !fault && image && HasPageContrast(image);
            [weak finish:ok ? @"content-rendered" : @"snapshot-error" code:fault.code];
        }];
    }];
}
@end

// Report only identity comparisons. A catalog record alone cannot tell us
// which application the framework actually sees in this process.
static void ReportWebApplication(BOOL launched, BOOL attached) {
    NSBundle *bundle = NSBundle.mainBundle;
    NSURL *url = MacWSPhysicalAppURL(bundle.bundleURL, YES);
    NSRunningApplication *app = NSRunningApplication.currentApplication;
    const char *identity = "standalone";
    if ([url.pathExtension.lowercaseString isEqual:@"app"]) {
        MacWSApplicationTarget target = {};
        if (MacWSReadApplicationTarget(url, &target) ||
            ![target.identifier isEqual:bundle.bundleIdentifier] ||
            !MacWSRunningOwner(&target, MacWSReadProcessGeneration(getpid())))
            identity = "unverified";
        else
            identity = MacWSApplicationMatches(&target, getpid(), app) ? "matched" : "mismatch";
    }
    printf("web-app pid=%d uid=%u identity=%s launched=%d attached=%d\n",
           getpid(), geteuid(), identity, launched, attached);
    fflush(stdout);
}

static int VerifyWebPage(BOOL online, BOOL launched, BOOL attachWindow) {
    if (!pthread_main_np() || !getuid() || getuid() != geteuid()) return 64;
    [NSApplication sharedApplication];
    // The same install name can be provided by Ventura's shared cache.
    void *framework = dlopen("/System/Library/Frameworks/WebKit.framework/Versions/A/WebKit",
                             RTLD_NOW | RTLD_LOCAL);
    Class web = framework ? NSClassFromString(@"WKWebView") : Nil;
    Class config = framework ? NSClassFromString(@"WKWebViewConfiguration") : Nil;
    Class store = framework ? NSClassFromString(@"WKWebsiteDataStore") : Nil;
    if (!web || !config || !store) return 69;
    WKWebViewConfiguration *options = [config new];
    options.websiteDataStore = [store nonPersistentDataStore];
    MacWSWebCheck *check = [MacWSWebCheck new];
    check.online = online;
    check.phase = @"request";
    WKWebView *view = [[web alloc] initWithFrame:NSMakeRect(0, 0, 640, 400) configuration:options];
    NSWindow *window = nil;
    if (attachWindow) {
        // No orderFront, activation or user documents. This tests a real
        // AppKit view hierarchy without taking over the user's desktop.
        window = [[NSWindow alloc] initWithContentRect:view.frame styleMask:NSWindowStyleMaskBorderless
                                               backing:NSBackingStoreBuffered defer:NO];
        window.releasedWhenClosed = NO;
        window.contentView = view;
        [window layoutIfNeeded];
    }
    if (launched) {
        BOOL attached = window && view.window == window && window.contentView == view;
        ReportWebApplication(launched, attached);
        if (attached != attachWindow) {
            [window close];
            return 1;
        }
    }
    view.navigationDelegate = check;
    NSURL *url = [NSURL URLWithString:MacWSWebCheckURL];
    WKNavigation *navigation = online
        ? [view loadRequest:[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:8]]
        : [view loadHTMLString:@"<!doctype html><style>button{font-size:32px}</style><button onclick=\"this.textContent='clicked'\">Ready</button>"
                       baseURL:nil];
    if (!navigation) [check finish:@"no-navigation" code:0];
    const double deadline = NSProcessInfo.processInfo.systemUptime + 10;
    while (!check.finished && NSProcessInfo.processInfo.systemUptime < deadline) {
        @autoreleasepool {
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.025]];
        }
    }
    view.navigationDelegate = nil;
    [view stopLoading];
    [window close];
    BOOL passed = check.finished && [check.phase isEqual:@"content-rendered"];
    if (!passed) {
        // Keep the original summary intact. Never emit the actual URL, error
        // message or page data. On timeout the current step is the last one.
        NSString *last = check.lastPhase ?: check.phase;
        fprintf(stdout, "web-progress pid=%d source=%s last=%s status=%ld\n",
                getpid(), online ? "https" : "local", last.UTF8String, (long)check.status);
    }
    fprintf(stdout, "web-check pid=%d source=%s phase=%s timeout=%d code=%ld\n",
            getpid(), online ? "https" : "local", check.phase.UTF8String, !check.finished, (long)check.code);
    if (passed) return 0;
    if (!check.finished) return MacWSCheckTimedOut;
    return [check.phase isEqual:@"process-terminated"] ? MacWSCheckContentTerminated : 1;
}

int MacWSVerifyWebContent(BOOL online) {
    return VerifyWebPage(online, NO, NO);
}

int MacWSVerifyWebApplication(BOOL online, BOOL attachWindow) {
    if (!pthread_main_np() || !getuid() || getuid() != geteuid()) return 64;
    [NSApplication sharedApplication];
    // A direct finishLaunching call did not publish the notification on
    // the reference Mac. Run the actual application loop in this fresh CLI.
    __block int result = MacWSCheckTimedOut;
    void (^stop)(void) = ^{
        [NSApp stop:nil];
        // stop: takes effect after the next event. Never wait for user input.
        [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined
            location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0
            context:nil subtype:0 data1:0 data2:0] atStart:YES];
    };
    NSTimer *deadline = [NSTimer scheduledTimerWithTimeInterval:3 repeats:NO block:^(NSTimer *timer) {
        (void)timer;
        ReportWebApplication(NO, NO);
        stop();
    }];
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    id observer = [center addObserverForName:NSApplicationDidFinishLaunchingNotification
        object:NSApp queue:nil usingBlock:^(NSNotification *note) {
            (void)note;
            if (!deadline.valid) return;
            [deadline invalidate];
            // Leave the launch notification before entering the bounded
            // WebKit run loop. The main dispatch queue must remain available.
            [NSTimer scheduledTimerWithTimeInterval:0 repeats:NO block:^(NSTimer *timer) {
                (void)timer;
                result = VerifyWebPage(online, YES, attachWindow);
                stop();
            }];
        }];
    [NSApp run];
    [deadline invalidate];
    [center removeObserver:observer];
    return result;
}
