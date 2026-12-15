#pragma once

#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <limits.h>

// Built with the iPhoneOS SDK, called inside the target macOS application.
// Resolve the macOS classes at the point of use. No AppKit singleton is
// created in a helper, a renderer or during dyld initialization.
typedef void (^MacWSDocumentResult)(BOOL accepted, const char *handler, int status);
typedef void (^MacWSControllerResult)(id document, BOOL alreadyOpen, NSError *error);

static id MacWSDocumentControllerForApplication(void) {
    // Avoid instantiating NSDocumentController for a delegate-only app.
    // Use runtime strings for the same reason as MacWSRuntimeString in AppInput.
    Class strings = objc_getClass("NSString");
    id bundle = [objc_getClass("NSBundle") mainBundle];
    id entries = [bundle objectForInfoDictionaryKey:
        [strings stringWithUTF8String:"CFBundleDocumentTypes"]];
    if (![entries isKindOfClass:objc_getClass("NSArray")]) return nil;
    NSString *key = [strings stringWithUTF8String:"NSDocumentClass"];
    for (id entry in entries) {
        if (![entry isKindOfClass:objc_getClass("NSDictionary")]) continue;
        id name = [entry objectForKey:key];
        if (![name isKindOfClass:strings] || ![name length]) continue;
        Class controller = objc_getClass("NSDocumentController");
        SEL shared = sel_registerName("sharedDocumentController");
        if (![controller respondsToSelector:shared]) return nil;
        return ((id (*)(id, SEL))objc_msgSend)(controller, shared);
    }
    return nil;
}

static BOOL MacWSControllerClaimsURL(id controller, NSURL *url) {
    SEL typeForURL = sel_registerName("typeForContentsOfURL:error:");
    SEL classForType = sel_registerName("documentClassForType:");
    SEL open = sel_registerName("openDocumentWithContentsOfURL:display:completionHandler:");
    if (![controller respondsToSelector:typeForURL] ||
        ![controller respondsToSelector:classForType] ||
        ![controller respondsToSelector:open]) return NO;
    NSError *error = nil;
    id type = ((id (*)(id, SEL, id, NSError **))objc_msgSend)(
        controller, typeForURL, url, &error);
    if (![type isKindOfClass:objc_getClass("NSString")] || ![type length]) return NO;
    return ((Class (*)(id, SEL, id))objc_msgSend)(controller, classForType, type) != Nil;
}

// The delegate's two void methods only witness delivery. A real document
// or a YES from openFile: is stronger. Never retry a delivered event through
// another entry point, even after a partial failure.
static void MacWSOpenUnclaimedURLs(id application, id delegate, NSArray<NSURL *> *urls,
                                  MacWSDocumentResult finish) {
    SEL openURLs = sel_registerName("application:openURLs:");
    SEL openFiles = sel_registerName("application:openFiles:");
    SEL openFile = sel_registerName("application:openFile:");
    if ([delegate respondsToSelector:openURLs]) {
        ((void (*)(id, SEL, id, id))objc_msgSend)(delegate, openURLs, application, urls);
        finish(YES, "delegate.application:openURLs:", 0);
    } else if ([delegate respondsToSelector:openFiles]) {
        NSMutableArray *paths = [NSMutableArray arrayWithCapacity:urls.count];
        for (NSURL *url in urls) [paths addObject:url.path];
        ((void (*)(id, SEL, id, id))objc_msgSend)(delegate, openFiles, application, paths);
        finish(YES, "delegate.application:openFiles:", 0);
    } else if ([delegate respondsToSelector:openFile]) {
        // Ventura Electron implements only this method. AppKit's private
        // fallback returned noErr without invoking the real delegate.
        BOOL ok = YES;
        for (NSURL *url in urls) {
            if (!((BOOL (*)(id, SEL, id, id))objc_msgSend)(
                    delegate, openFile, application, url.path)) ok = NO;
        }
        finish(ok, "delegate.application:openFile:", ok ? 0 : -1);
    } else {
        // Ventura 13.4 runtime type s24@0:8@16. Retain AppKit's normal
        // post-AppleEvent entry when no public handler claims these URLs.
        SEL open = sel_registerName("_handleAEOpenDocumentsForURLs:");
        if (![application respondsToSelector:open]) {
            finish(NO, "unavailable", INT_MIN);
            return;
        }
        int16_t status = ((int16_t (*)(id, SEL, id))objc_msgSend)(application, open, urls);
        finish(status == 0, "_handleAEOpenDocumentsForURLs:", status);
    }
}

static void MacWSOpenOneManagedDocument(id controller, NSURL *url,
                                        MacWSDocumentResult finish) {
    // AppKit calls back on the main thread, either inline or later. Each
    // URL consumes one slot even if the app repeats its completion.
    __block BOOL consumed = NO;
    MacWSControllerResult reply = ^(id document, BOOL alreadyOpen, NSError *error) {
        (void)alreadyOpen;
        if (consumed) return;
        consumed = YES;
        BOOL ok = document != nil && error == nil;
        finish(ok, "NSDocumentController", ok ? 0 : -1);
    };
    ((void (*)(id, SEL, id, BOOL, MacWSControllerResult))objc_msgSend)(controller,
        sel_registerName("openDocumentWithContentsOfURL:display:completionHandler:"),
        url, YES, reply);
}

// NSApplication.h routes a declared document class through the document
// controller even when the delegate also handles URLs. Legacy file delegates
// retain their original priority, as in the native AppKit replay.
static void MacWSRouteDocumentURLs(id application, id delegate, NSArray<NSURL *> *urls,
                                   MacWSDocumentResult finish) {
    if (!urls.count) {
        finish(NO, "empty", -1);
        return;
    }
    BOOL legacy = ![delegate respondsToSelector:sel_registerName("application:openURLs:")] &&
        ([delegate respondsToSelector:sel_registerName("application:openFiles:")] ||
         [delegate respondsToSelector:sel_registerName("application:openFile:")]);
    id controller = legacy ? nil : MacWSDocumentControllerForApplication();
    if (!controller) {
        MacWSOpenUnclaimedURLs(application, delegate, urls, finish);
        return;
    }

    NSMutableArray *managed = [NSMutableArray array];
    NSMutableArray *unclaimed = [NSMutableArray array];
    for (NSURL *url in urls)
        [(MacWSControllerClaimsURL(controller, url) ? managed : unclaimed) addObject:url];
    if (!managed.count) {
        MacWSOpenUnclaimedURLs(application, delegate, urls, finish);
        return;
    }

    // Size the transaction before the first potentially synchronous call.
    // No shared current-document pointer or nested run loop across opens.
    BOOL mixed = unclaimed.count != 0;
    __block NSUInteger remaining = managed.count + (mixed ? 1 : 0);
    __block BOOL accepted = YES;
    MacWSDocumentResult completed = ^(BOOL ok, const char *handler, int status) {
        (void)handler;
        (void)status;
        if (!ok) accepted = NO;
        if (--remaining == 0)
            finish(accepted, mixed ? "NSDocumentController+delegate" : "NSDocumentController",
                   accepted ? 0 : -1);
    };
    if (mixed) MacWSOpenUnclaimedURLs(application, delegate, unclaimed, completed);
    for (NSURL *url in managed) MacWSOpenOneManagedDocument(controller, url, completed);
}
