#pragma once
#import <AppKit/AppKit.h>
#include <dlfcn.h>
#include <pthread.h>
#include <unistd.h>

// Use the public JavaScriptCore Objective-C interface on demand. Do not
// load a script engine during login, wallpaper setup or application launch.
@protocol MacWSScriptValue <NSObject>
- (BOOL)isNumber;
- (double)toDouble;
@end

@protocol MacWSScriptContext <NSObject>
- (id<MacWSScriptValue>)evaluateScript:(NSString *)source;
- (id)exception;
@end

static BOOL MacWSContentCheckUser(void) {
    return pthread_main_np() && getuid() >= 501 && getuid() == geteuid() &&
        getgid() != 0 && getgid() == getegid();
}

// Only constant inputs. Flush before crossing each framework boundary so
// a process which exits during a call leaves its last attempted operation.
static void MacWSContentProgress(const char *source, const char *step) {
    printf("content-check pid=%d source=%s step=%s\n", getpid(), source, step);
    fflush(stdout);
}

static int MacWSVerifyScriptEngine(void) {
    if (!MacWSContentCheckUser()) return 64;
    MacWSContentProgress("script", "load");
    void *framework = dlopen("/System/Library/Frameworks/JavaScriptCore.framework/"
                             "Versions/A/JavaScriptCore", RTLD_NOW | RTLD_LOCAL);
    Class cls = framework ? NSClassFromString(@"JSContext") : Nil;
    if (!cls) return 69;
    MacWSContentProgress("script", "context");
    id<MacWSScriptContext> context = [cls new];
    if (!context) return 1;
    MacWSContentProgress("script", "evaluate");
    id<MacWSScriptValue> value = [context evaluateScript:
        @"const numbers = new Uint8Array([1, 2, 3, 4]); numbers.reduce((a, b) => a + b, 0)"];
    if (context.exception || !value.isNumber || value.toDouble != 10) return 1;
    MacWSContentProgress("script", "reuse");
    value = [context evaluateScript:@"numbers[2] *= 9; numbers[2]"];
    if (context.exception || !value.isNumber || value.toDouble != 27) return 1;
    MacWSContentProgress("script", "matched");
    return 0;
}

// Only retain a bounded Apple service identifier from the error for this
// fixed fixture. Descriptions can include other paths and session details.
static void MacWSReportImportError(NSError *error) {
    for (int depth = 0; depth < 3 && [error isKindOfClass:NSError.class]; ++depth) {
        BOOL cocoa = [error.domain isEqual:NSCocoaErrorDomain];
        NSString *service = @"unknown";
        NSString *debug = error.userInfo[NSDebugDescriptionErrorKey];
        if (cocoa && error.code == NSXPCConnectionInvalid &&
            [debug isKindOfClass:NSString.class] && debug.length < 2048) {
            NSRange name = [debug rangeOfString:
                @"(?<![a-zA-Z0-9_.-])com[.]apple[.][a-zA-Z0-9_-]+(?:[.][a-zA-Z0-9_-]+)*"
                 options:NSRegularExpressionSearch];
            if (name.location != NSNotFound && name.length <= 128)
                service = [debug substringWithRange:name];
        }
        printf("html-import pid=%d cocoa=%d code=%ld depth=%d service=%s\n", getpid(),
               cocoa, (long)error.code, depth, service.UTF8String);
        error = error.userInfo[NSUnderlyingErrorKey];
    }
}

// Common document import for AppKit editors and rich-text controls. A
// passing import alone can never establish web page rendering or scripts.
static int MacWSVerifyHTMLImport(void) {
    if (!MacWSContentCheckUser()) return 64;
    MacWSContentProgress("html", "appkit");
    [NSApplication sharedApplication];
    NSData *bytes = [@"<!doctype html><meta charset='utf-8'>"
                     @"<p>A &amp; <b>文本</b> 728</p>" dataUsingEncoding:NSUTF8StringEncoding];
    MacWSContentProgress("html", "import");
    NSError *error = nil;
    NSAttributedString *text = [[NSAttributedString alloc] initWithData:bytes
        options:@{NSDocumentTypeDocumentOption:NSHTMLTextDocumentType,
                  NSCharacterEncodingDocumentOption:@(NSUTF8StringEncoding),
                  NSTimeoutDocumentOption:@5}
        documentAttributes:nil error:&error];
    if (error || !text.length) {
        MacWSReportImportError(error);
        return 1;
    }
    NSString *body = [text.string stringByTrimmingCharactersInSet:
                      NSCharacterSet.whitespaceAndNewlineCharacterSet];
    if (![body isEqual:@"A & 文本 728"]) return 1;
    MacWSContentProgress("html", "matched");
    return 0;
}
