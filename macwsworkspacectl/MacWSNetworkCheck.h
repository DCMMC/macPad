#pragma once

#import <Foundation/Foundation.h>
#include "../include/macws_session_result.h"
#include <pthread.h>
#include <stdio.h>
#include <sys/sysctl.h>
#include <unistd.h>

// Explicit CLI control for the Foundation network path. No user-supplied
// URLs, shared login state, page rendering or inspection of the user's data.
static NSString *const MacWSNetworkTarget = @"https://example.com/";
enum { MacWSNetworkLimit = 64 * 1024 };

static BOOL MacWSNetworkUserAllowed(void) {
    uid_t uid = getuid();
    gid_t gid = getgid();
    if (!uid || !gid || uid != geteuid() || gid != getegid()) return NO;
    if (uid == 501 && gid == 501) return YES;
    // Also allow an ordinary desktop user for the macOS reference run.
    char machine[64] = {0};
    size_t length = sizeof(machine);
    return uid >= 501 && !sysctlbyname("hw.machine", machine, &length, NULL, 0) &&
        (!strcmp(machine, "arm64") || !strcmp(machine, "x86_64"));
}

static BOOL MacWSNetworkContentMatches(NSData *data) {
    if (!data.length || data.length > MacWSNetworkLimit) return NO;
    NSString *html = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (![html containsString:@"<title>Example Domain</title>"]) return NO;
    NSRange body = [html rangeOfString:@"<body>"];
    if (body.location == NSNotFound) return NO;
    NSUInteger start = NSMaxRange(body);
    return [html rangeOfString:@"documentation" options:NSCaseInsensitiveSearch
                        range:NSMakeRange(start, html.length - start)].location != NSNotFound;
}

static NSURLSessionConfiguration *MacWSNetworkConfiguration(void) {
    NSURLSessionConfiguration *config = NSURLSessionConfiguration.ephemeralSessionConfiguration;
    config.HTTPCookieStorage = nil;
    config.HTTPShouldSetCookies = NO;
    config.HTTPCookieAcceptPolicy = NSHTTPCookieAcceptPolicyNever;
    config.URLCredentialStorage = nil;
    config.URLCache = nil;
    config.requestCachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
    config.timeoutIntervalForRequest = 8;
    config.timeoutIntervalForResource = 8;
    return config;
}

@interface MacWSNetworkCheck : NSObject <NSURLSessionDataDelegate>
@property(nonatomic, strong) NSMutableData *body;
@property(nonatomic, copy) NSString *phase;
@property(nonatomic) NSInteger status;
@property(nonatomic) NSInteger code;
@property(nonatomic) BOOL finished;
@end

@implementation MacWSNetworkCheck
- (void)finish:(NSString *)phase code:(NSInteger)code {
    if (_finished) return;
    self.phase = phase;
    _code = code;
    _finished = YES;
}

- (void)URLSession:(NSURLSession *)session didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
    completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))reply {
    (void)session;
    BOOL trust = [challenge.protectionSpace.authenticationMethod
        isEqualToString:NSURLAuthenticationMethodServerTrust];
    if (!trust) [self finish:@"credentials-refused" code:0];
    reply(trust ? NSURLSessionAuthChallengePerformDefaultHandling
                : NSURLSessionAuthChallengeCancelAuthenticationChallenge, nil);
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
    completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))reply {
    (void)task;
    [self URLSession:session didReceiveChallenge:challenge completionHandler:reply];
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
    completionHandler:(void (^)(NSURLRequest *))reply {
    (void)session; (void)task; (void)request;
    _status = response.statusCode;
    [self finish:@"redirect-refused" code:0];
    reply(nil);
}

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task
    didReceiveResponse:(NSURLResponse *)response
    completionHandler:(void (^)(NSURLSessionResponseDisposition))reply {
    (void)session; (void)task;
    _status = [response isKindOfClass:NSHTTPURLResponse.class]
        ? ((NSHTTPURLResponse *)response).statusCode : 0;
    if (_status != 200 || ![response.URL.absoluteString isEqualToString:MacWSNetworkTarget])
        [self finish:@"unexpected-response" code:0];
    else if (response.expectedContentLength > MacWSNetworkLimit)
        [self finish:@"too-large" code:0];
    else if (!_finished)
        _body = [NSMutableData data];
    reply(_finished ? NSURLSessionResponseCancel : NSURLSessionResponseAllow);
}

- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task
    didReceiveData:(NSData *)data {
    (void)session;
    if (_finished) return;
    if (data.length > MacWSNetworkLimit - _body.length) {
        [self finish:@"too-large" code:0];
        [task cancel];
        return;
    }
    [_body appendData:data];
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    didCompleteWithError:(NSError *)error {
    (void)session; (void)task;
    if (_finished) return;
    if (error) {
        BOOL timeout = [error.domain isEqualToString:NSURLErrorDomain] && error.code == NSURLErrorTimedOut;
        [self finish:timeout ? @"timeout" : @"network-error" code:error.code];
        return;
    }
    BOOL matched = _status == 200 && MacWSNetworkContentMatches(_body);
    [self finish:matched ? @"content-matched" : @"content-mismatch" code:0];
}
@end

static int MacWSVerifyNetwork(void) {
    if (!pthread_main_np() || !MacWSNetworkUserAllowed()) return 64;
    MacWSNetworkCheck *check = [MacWSNetworkCheck new];
    NSURLSession *session = [NSURLSession sessionWithConfiguration:MacWSNetworkConfiguration()
        delegate:check delegateQueue:NSOperationQueue.mainQueue];
    NSURLSessionDataTask *task = [session dataTaskWithURL:[NSURL URLWithString:MacWSNetworkTarget]];
    const double deadline = NSProcessInfo.processInfo.systemUptime + 10;
    [task resume];
    while (!check.finished && NSProcessInfo.processInfo.systemUptime < deadline) {
        @autoreleasepool {
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.025]];
        }
    }
    if (!check.finished) [check finish:@"timeout" code:NSURLErrorTimedOut];
    [session invalidateAndCancel];
    fprintf(stdout, "network-check pid=%d phase=%s status=%ld bytes=%lu timeout=%d code=%ld\n",
            getpid(), check.phase.UTF8String, (long)check.status, (unsigned long)check.body.length,
            [check.phase isEqualToString:@"timeout"], (long)check.code);
    if ([check.phase isEqualToString:@"timeout"]) return MacWSCheckTimedOut;
    return [check.phase isEqualToString:@"content-matched"] ? 0 : 1;
}
