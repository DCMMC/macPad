#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>
#import <dlfcn.h>
#include <unistd.h>
#include <pthread.h>
#include <stdint.h>
#import "MacWSWebContent.h"

// Load WebKit only for these explicit tests. macwsworkspacectl is also
// used during bootstrap, before a WebKit process could be activated.
@interface MacWSWebCheck : NSObject <WKNavigationDelegate>
@property(nonatomic, copy) NSString *phase;
@property(nonatomic) NSInteger code;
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
    NSString *expected = _online ? @"https://example.com/" : @"about:blank";
    BOOL valid = [action.request.URL.absoluteString isEqual:expected];
    if (!valid) [self finish:@"unexpected-url" code:0];
    handler(valid ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)view didCommitNavigation:(WKNavigation *)navigation {
    (void)view; (void)navigation;
    if (!_finished) self.phase = @"commit";
}
- (void)webView:(WKWebView *)view didFinishNavigation:(WKNavigation *)navigation {
    (void)navigation;
    if (_finished) return;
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

int MacWSVerifyWebContent(BOOL online) {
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
    view.navigationDelegate = check;
    NSURL *url = [NSURL URLWithString:@"https://example.com/"];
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
    fprintf(stdout, "web-check pid=%d source=%s phase=%s timeout=%d code=%ld\n",
            getpid(), online ? "https" : "local", check.phase.UTF8String, !check.finished, (long)check.code);
    return check.finished && [check.phase isEqual:@"content-rendered"] ? 0 : 1;
}
