#pragma once

#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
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

// Public macOS SDK declarations absent from the iPhoneOS SDK. AEDataModel.h
// packs AEDesc at two-byte alignment, including on arm64. The native replay
// checks this layout against the host SDK.
#pragma pack(push, 2)
typedef struct {
    uint32_t descriptorType;
    void *dataHandle;
} MacWSDocumentEvent;
#pragma pack(pop)
typedef int16_t (*MacWSDocumentEventHandler)(const MacWSDocumentEvent *,
                                           MacWSDocumentEvent *, void *);

// Foundation/NSAppleEventDescriptor.h and NSAppleEventManager.h
@protocol MacWSDocumentDescriptor <NSObject>
+ (instancetype)currentProcessDescriptor;
+ (instancetype)listDescriptor;
+ (instancetype)descriptorWithFileURL:(NSURL *)url;
+ (instancetype)appleEventWithEventClass:(uint32_t)eventClass eventID:(uint32_t)eventID
                       targetDescriptor:(id)target returnID:(int16_t)returnID
                          transactionID:(int32_t)transactionID;
- (void)insertDescriptor:(id)descriptor atIndex:(NSInteger)index;
- (void)setParamDescriptor:(id)descriptor forKeyword:(uint32_t)keyword;
- (id<MacWSDocumentDescriptor>)paramDescriptorForKeyword:(uint32_t)keyword;
- (NSInteger)numberOfItems;
- (int16_t)returnID;
- (int32_t)transactionID;
- (const MacWSDocumentEvent *)aeDesc;
@end

@protocol MacWSDocumentEventManager <NSObject>
+ (instancetype)sharedAppleEventManager;
- (id)currentAppleEvent;
- (int16_t)dispatchRawAppleEvent:(const MacWSDocumentEvent *)event
                  withRawReply:(MacWSDocumentEvent *)reply handlerRefCon:(void *)refCon;
@end

// NSApplication.h: application:openFiles: is void, but replyToOpenOrPrint:
// can report cancellation or failure on the current event. Dispatch to the
// existing process-local Cocoa handler. No send-to-self, run loop or wait.
// NO means no dispatch was attempted and the direct delegate is still safe.
static BOOL MacWSDispatchOpenFiles(NSArray<NSURL *> *urls, MacWSDocumentResult finish) {
    Class<MacWSDocumentDescriptor> descriptors = objc_getClass("NSAppleEventDescriptor");
    Class<MacWSDocumentEventManager> managers = objc_getClass("NSAppleEventManager");
    id<MacWSDocumentEventManager> manager = [managers sharedAppleEventManager];
    if (!descriptors || !manager) return NO;

    // AppleEvents.h, AEDataModel.h. Look up the current registration each
    // time. Before finishLaunching AppKit may not have installed odoc yet.
    int16_t (*lookup)(uint32_t, uint32_t, MacWSDocumentEventHandler *, void **, uint8_t)
        = dlsym(RTLD_DEFAULT, "AEGetEventHandler");
    int16_t (*duplicate)(const MacWSDocumentEvent *, MacWSDocumentEvent *)
        = dlsym(RTLD_DEFAULT, "AEDuplicateDesc");
    int16_t (*dispose)(MacWSDocumentEvent *) = dlsym(RTLD_DEFAULT, "AEDisposeDesc");
    int16_t (*readParam)(const MacWSDocumentEvent *, uint32_t, uint32_t, uint32_t *,
                         void *, long, long *) = dlsym(RTLD_DEFAULT, "AEGetParamPtr");
    MacWSDocumentEventHandler handler = NULL;
    void *refCon = NULL;
    if (!lookup || !duplicate || !dispose || !readParam ||
        lookup('aevt', 'odoc', &handler, &refCon, false) || !handler) return NO;

    id<MacWSDocumentDescriptor> target = [descriptors currentProcessDescriptor];
    id<MacWSDocumentDescriptor> list = [descriptors listDescriptor];
    if (!target || !list) return NO;
    for (NSURL *url in urls) {
        id item = [descriptors descriptorWithFileURL:url];
        if (!item) return NO;
        [list insertDescriptor:item atIndex:0]; // append
    }
    id<MacWSDocumentDescriptor> event = [descriptors appleEventWithEventClass:'aevt'
        eventID:'odoc' targetDescriptor:target returnID:-1 transactionID:0];
    [event setParamDescriptor:list forKeyword:'----'];
    if (![event aeDesc] ||
        [[event paramDescriptorForKeyword:'----'] numberOfItems] != (NSInteger)urls.count) return NO;
    id<MacWSDocumentDescriptor> reply = [descriptors appleEventWithEventClass:'aevt'
        eventID:'ansr' targetDescriptor:target returnID:[event returnID]
        transactionID:[event transactionID]];
    // The manager needs a mutable reply. Foundation owns its const aeDesc.
    MacWSDocumentEvent raw = {0};
    if (![reply aeDesc] || duplicate([reply aeDesc], &raw)) return NO;
    int status;
    @try {
        status = [manager dispatchRawAppleEvent:[event aeDesc]
                                  withRawReply:&raw handlerRefCon:refCon];
        if (!status) {
            int32_t error = 0;
            long size = 0;
            int result = readParam(&raw, 'errn', 'long', NULL, &error, sizeof(error), &size);
            // Success and no inline reply both omit keyErrorNumber. Only
            // acknowledge delivery, never infer that the document is visible.
            if (!result) status = size == sizeof(error) ? error : -1700;
            else if (result != -1701 /* errAEDescNotFound */) status = result;
        }
    } @finally {
        dispose(&raw);
    }
    finish(status == 0, "AppKit.odoc.openFiles:", status);
    return YES;
}

// A void delegate method only witnesses delivery. A real document or a YES
// from openFile: is stronger. Never retry a delivered event through another
// entry point, even after a partial failure.
static void MacWSOpenUnclaimedURLs(id application, id delegate, NSArray<NSURL *> *urls,
                                  MacWSDocumentResult finish) {
    SEL openURLs = sel_registerName("application:openURLs:");
    SEL openFiles = sel_registerName("application:openFiles:");
    SEL openFile = sel_registerName("application:openFile:");
    if ([delegate respondsToSelector:openURLs]) {
        ((void (*)(id, SEL, id, id))objc_msgSend)(delegate, openURLs, application, urls);
        finish(YES, "delegate.application:openURLs:", 0);
    } else if ([delegate respondsToSelector:openFiles]) {
        if (MacWSDispatchOpenFiles(urls, finish)) return;
        // Direct delivery has no event of its own. A reply here would
        // modify an unrelated outer event on the same thread.
        Class<MacWSDocumentEventManager> managers = objc_getClass("NSAppleEventManager");
        if ([[managers sharedAppleEventManager] currentAppleEvent]) {
            finish(NO, "AppKit.busy.openFiles:", -1708); // errAEEventNotHandled
            return;
        }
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
        // Preserve the Cocoa status for the existing local log. Never send
        // URLs, localized descriptions or userInfo over the input channel.
        NSInteger code = [error.domain isEqual:NSCocoaErrorDomain] ? error.code : 0;
        int failure = code > 0 && code <= INT_MAX ? (int)code : -1;
        finish(ok, "NSDocumentController", ok ? 0 : failure);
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
    __block int failure = 0;
    MacWSDocumentResult completed = ^(BOOL ok, const char *handler, int status) {
        (void)handler;
        if (!ok && !failure) failure = status ?: -1;
        if (--remaining == 0)
            finish(!failure, mixed ? "NSDocumentController+delegate" : "NSDocumentController",
                   failure);
    };
    if (mixed) MacWSOpenUnclaimedURLs(application, delegate, unclaimed, completed);
    for (NSURL *url in managed) MacWSOpenOneManagedDocument(controller, url, completed);
}
