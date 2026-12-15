"""Replay public WebKit delegate callbacks with synthetic responses, offline."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


WORKSPACE = Path(__file__).resolve().parents[1] / "macwsworkspacectl"
DRIVER = r"""
#import "MacWSWebContent.m"

// Use Foundation responses. A WKNavigationResponse cannot be constructed
// directly and the offline replay must not start a browser process.
@interface Reply : NSObject
@property(nonatomic, strong) NSURLResponse *response;
@property(nonatomic, getter=isForMainFrame) BOOL forMainFrame;
@property(nonatomic) BOOL canShowMIMEType;
@end
@implementation Reply
@end

@interface Page : NSObject
@property(nonatomic, strong) NSURL *URL;
@property(nonatomic) BOOL stopped;
- (void)stopLoading;
@end
@implementation Page
- (void)stopLoading { _stopped = YES; }
@end
static Page *page;

static MacWSWebCheck *start(void) {
    page = [Page new];
    MacWSWebCheck *check = [MacWSWebCheck new];
    check.online = YES;
    check.phase = @"request";
    [check webView:(id)page didStartProvisionalNavigation:nil];
    return check;
}

static void receive(MacWSWebCheck *check, Reply *reply, WKNavigationResponsePolicy expected) {
    __block unsigned count = 0;
    [check webView:(id)page decidePolicyForNavigationResponse:(id)reply
           decisionHandler:^(WKNavigationResponsePolicy policy) {
        assert(policy == expected);
        count++;
    }];
    assert(count == 1);
}

int main(void) {
    @autoreleasepool {
        NSURL *fixed = [NSURL URLWithString:@"https://example.com/"];
        NSURL *other = [NSURL URLWithString:@"https://example.com/wrong"];
        for (int index = 0; index < 6; ++index) {
            MacWSWebCheck *check = start();
            Reply *reply = [Reply new];
            reply.forMainFrame = index != 1;
            reply.canShowMIMEType = index != 2;
            reply.response = index == 3
                ? [[NSURLResponse alloc] initWithURL:fixed MIMEType:@"text/html"
                              expectedContentLength:0 textEncodingName:nil]
                : [[NSHTTPURLResponse alloc] initWithURL:index == 4 ? other : fixed
                    statusCode:index == 5 ? 404 : 200 HTTPVersion:@"HTTP/1.1" headerFields:nil];
            receive(check, reply, index ? WKNavigationResponsePolicyCancel : WKNavigationResponsePolicyAllow);
            if (index) {
                assert(check.finished && [check.phase isEqual:@"unexpected-response"]);
                assert([check.lastPhase isEqual:@"provisional"]);
                assert(check.status == (index == 3 ? 0 : index == 5 ? 404 : 200));
            } else {
                assert(!check.finished && [check.phase isEqual:@"response"]);
                [check webView:(id)page didCommitNavigation:nil];
                // No final view URL is not sufficient even after a 200.
                [check webView:(id)page didFinishNavigation:nil];
                assert(check.finished && [check.phase isEqual:@"unexpected-document"]);
                assert([check.lastPhase isEqual:@"commit"]);
            }
        }
        MacWSWebCheck *check = start();
        [check webView:(id)page didReceiveServerRedirectForProvisionalNavigation:nil];
        [check webViewWebContentProcessDidTerminate:(id)page];
        assert(page.stopped && [check.phase isEqual:@"redirect"] && [check.lastPhase isEqual:@"provisional"]);
        for (NSString *step in @[@"request", @"provisional", @"response", @"commit", @"document", @"snapshot"]) {
            check = start();
            check.phase = step;
            [check webViewWebContentProcessDidTerminate:(id)page];
            [check webView:(id)page didCommitNavigation:nil];
            receive(check, [Reply new], WKNavigationResponsePolicyCancel);
            assert([check.lastPhase isEqual:step] && [check.phase isEqual:@"process-terminated"]);
        }
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS SDK")
class WebResponse(unittest.TestCase):
    def test_response_policy_and_termination_phase(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "response-replay"
            subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wall", "-Wextra", "-Werror",
                            "-Wno-deprecated-declarations", "-framework", "AppKit", "-framework",
                            "CoreGraphics", "-I", WORKSPACE, "-x", "objective-c", "-", "-o", binary],
                           input=DRIVER, text=True, check=True, timeout=60)
            subprocess.run([binary], timeout=10, check=True)


if __name__ == "__main__":
    unittest.main()
