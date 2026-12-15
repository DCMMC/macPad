"""Offline Foundation replay. No network task runs in the automated suite."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


WORKSPACE = Path(__file__).resolve().parents[1] / "macwsworkspacectl"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS tools required")
class FoundationNetworkCheck(unittest.TestCase):
    def test_offline_session_settings_response_bounds_and_error_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "network-check"
            subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wall", "-Wextra", "-Werror",
                            "-framework", "Foundation", "-I", WORKSPACE,
                            "-x", "objective-c", "-", "-o", binary],
                           input=REPLAY, text=True, check=True, timeout=60)
            subprocess.run([binary], check=True, timeout=10)


REPLAY = r"""
#import "MacWSNetworkCheck.h"
#include <assert.h>

static NSURLSession *session;
static NSURLSessionDataTask *task;

static NSData *bytes(NSString *text) {
    return [text dataUsingEncoding:NSUTF8StringEncoding];
}

static NSHTTPURLResponse *response(NSString *url, NSInteger status, NSInteger length) {
    return [[NSHTTPURLResponse alloc] initWithURL:[NSURL URLWithString:url] statusCode:status
        HTTPVersion:@"HTTP/1.1" headerFields:length >= 0 ? @{@"Content-Length": @(length).stringValue} : @{}];
}

static MacWSNetworkCheck *receive(NSHTTPURLResponse *http, NSURLSessionResponseDisposition expected) {
    MacWSNetworkCheck *check = [MacWSNetworkCheck new];
    __block int calls = 0;
    [check URLSession:session dataTask:task didReceiveResponse:http
        completionHandler:^(NSURLSessionResponseDisposition disposition) {
            calls++;
            assert(disposition == expected);
        }];
    assert(calls == 1 && check.status == http.statusCode);
    return check;
}

int main(void) {
    @autoreleasepool {
        (void)&MacWSVerifyNetwork;
        NSURLSessionConfiguration *options = MacWSNetworkConfiguration();
        assert(!options.HTTPCookieStorage && !options.HTTPShouldSetCookies);
        assert(options.HTTPCookieAcceptPolicy == NSHTTPCookieAcceptPolicyNever);
        assert(!options.URLCredentialStorage && !options.URLCache);
        assert(options.requestCachePolicy == NSURLRequestReloadIgnoringLocalCacheData);
        assert(options.timeoutIntervalForResource == 8 && options.timeoutIntervalForRequest == 8);

        assert(!MacWSNetworkContentMatches(bytes(@"<body>documentation")));
        assert(!MacWSNetworkContentMatches(bytes(@"<title>Example Domain</title><body>")));
        assert(!MacWSNetworkContentMatches(bytes(@"documentation<title>Example Domain</title><body>Oops")));
        assert(!MacWSNetworkContentMatches([NSData dataWithBytes:"\xff" length:1]));
        NSString *target = @"https://example.com/";
        session = [NSURLSession sessionWithConfiguration:options];
        // The task stays suspended. The delegate receives synthetic callbacks.
        task = [session dataTaskWithURL:[NSURL URLWithString:target]];
        NSHTTPURLResponse *ok = response(target, 200, -1);
        MacWSNetworkCheck *check = receive(ok, NSURLSessionResponseAllow);
        [check URLSession:session dataTask:task didReceiveData:bytes(@"<title>Example Domain</title><body>doc")];
        [check URLSession:session dataTask:task didReceiveData:bytes(@"umentation</body>")];
        assert(!check.finished);
        [check URLSession:session task:task didCompleteWithError:nil];
        assert(check.finished && [check.phase isEqual:@"content-matched"] && !check.code);

        for (NSHTTPURLResponse *other in @[response(target, 403, 0),
                                          response(@"https://other.invalid/", 200, 0),
                                          response(@"http://example.com/", 200, 0)]) {
            check = receive(other, NSURLSessionResponseCancel);
            assert(check.finished && [check.phase isEqual:@"unexpected-response"]);
        }
        check = receive(response(target, 200, MacWSNetworkLimit + 1), NSURLSessionResponseCancel);
        assert(check.finished && [check.phase isEqual:@"too-large"]);
        check = receive(ok, NSURLSessionResponseAllow);
        [check URLSession:session dataTask:task didReceiveData:[NSMutableData dataWithLength:MacWSNetworkLimit]];
        assert(!check.finished);
        [check URLSession:session dataTask:task didReceiveData:bytes(@"x")];
        assert(check.finished && check.body.length == MacWSNetworkLimit && [check.phase isEqual:@"too-large"]);

        check = [MacWSNetworkCheck new];
        __block int calls = 0;
        [check URLSession:session task:task willPerformHTTPRedirection:response(target, 302, -1)
            newRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:target]]
            completionHandler:^(NSURLRequest *request) { calls++; assert(!request); }];
        assert(calls == 1 && check.status == 302 && [check.phase isEqual:@"redirect-refused"]);
        check = receive(ok, NSURLSessionResponseAllow);
        [check URLSession:session task:task didCompleteWithError:
            [NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorTimedOut userInfo:nil]];
        assert([check.phase isEqual:@"timeout"] && check.code == NSURLErrorTimedOut);
        [session invalidateAndCancel];
    }
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
