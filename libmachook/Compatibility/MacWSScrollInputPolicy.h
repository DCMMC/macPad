#pragma once

#import "MacWSCatalystInputPolicy.h"
#import "macws_host_protocol.h"
#import <objc/message.h>
#import <objc/runtime.h>
#include <unistd.h>

// One routing decision feeds the global-hit gate, the wheel poster and
// NSEvent construction. The Electron-only gain is not a Chromium default.
typedef enum {
    MacWSScrollNative,
    MacWSScrollElectron,
    MacWSScrollCatalyst,
    MacWSScrollChromiumRenderer,
} MacWSScrollRoute;

// Metadata for AppInput's existing main-thread NSWindow scroll session.
// No renderer/view pointers survive a dispatch.
typedef struct {
    uint32_t windowNumber;
    MacWSInputSource source;
    BOOL awaitingMomentum;
    BOOL momentum;
} MacWSChromiumScrollSession;

static inline BOOL MacWSChromiumRendererHit(id window, CGPoint point) {
    // Chrome 150 and Electron both reported RenderWidgetHostViewCocoa in
    // AppInput. Chrome 158 arm64 4C4C4496-5555-3144-A1C3-394AAE0D5F9B
    // implements -scrollWheel: directly at +0x6a74d40. Require that actual
    // responder at this point. Toolbars, overlays and AppKit scroll views
    // inside the same application keep their native wheel route.
    Class renderer = objc_lookUpClass("RenderWidgetHostViewCocoa");
    Class view = objc_lookUpClass("NSView");
    Class nativeWindow = objc_lookUpClass("NSWindow");
    if (!renderer || !view || !nativeWindow || ![window isKindOfClass:nativeWindow] ||
        ![window respondsToSelector:sel_registerName("_willBeginViewScrolling")] ||
        ![window respondsToSelector:sel_registerName("_didEndViewScrolling")] ||
        ![window respondsToSelector:sel_registerName("_latchViewForScrollEvent:")])
        return NO;

    typedef id (*GetObject)(id, SEL);
    typedef CGPoint (*Convert)(id, SEL, CGPoint, id);
    typedef CGRect (*Bounds)(id, SEL);
    typedef id (*HitTest)(id, SEL, CGPoint);
    typedef BOOL (*IsDescendant)(id, SEL, id);
    SEL owner = sel_registerName("window");
    SEL convert = sel_registerName("convertPoint:fromView:");
    id content = ((GetObject)objc_msgSend)(window, sel_registerName("contentView"));
    if (![content isKindOfClass:view] || ((GetObject)objc_msgSend)(content, owner) != window)
        return NO;
    CGPoint local = ((Convert)objc_msgSend)(content, convert, point, nil);
    CGRect bounds = ((Bounds)objc_msgSend)(content, sel_registerName("bounds"));
    if (!CGRectContainsPoint(bounds, local)) return NO;

    // NSView.hitTest: expects superview coordinates, even for a content view
    // with an offset frame. An unparented content view uses window points.
    id parent = ((GetObject)objc_msgSend)(content, sel_registerName("superview"));
    CGPoint hitPoint = parent ? ((Convert)objc_msgSend)(parent, convert, point, nil) : point;
    id hit = ((HitTest)objc_msgSend)(content, sel_registerName("hitTest:"), hitPoint);
    if (![hit isKindOfClass:renderer] || ![hit isKindOfClass:view] ||
        ((GetObject)objc_msgSend)(hit, owner) != window ||
        !((IsDescendant)objc_msgSend)(hit, sel_registerName("isDescendantOf:"), content))
        return NO;

    SEL wheel = sel_registerName("scrollWheel:");
    Method method = class_getInstanceMethod(renderer, wheel);
    Method inherited = class_getInstanceMethod(class_getSuperclass(renderer), wheel);
    return method && inherited &&
        method_getImplementation(method) != method_getImplementation(inherited) &&
        class_getInstanceMethod(object_getClass(hit), wheel) == method;
}

static inline MacWSScrollRoute MacWSResolveScrollRoute(
        const MacWSInputRecord *record, id window, NSInteger windowNumber,
        CGPoint point, id sessionWindow, MacWSChromiumScrollSession session) {
    if (!window || record->kind != MacWSInputKindScroll) return MacWSScrollNative;
    Class electron = objc_lookUpClass("ElectronNSWindow");
    if (electron && [window isKindOfClass:electron]) return MacWSScrollElectron;
    if (MacWSCatalystWindowUsesProcessLocalInputAtPoint(window, point))
        return MacWSScrollCatalyst;

    if (windowNumber <= 0 || MacWSInputWindowIDForScene(record->sceneID) != windowNumber ||
        (record->source != MacWSInputSourceFinger &&
         record->source != MacWSInputSourceIndirectPointer) ||
        (record->flags & MacWSInputFlagGlobalSystemSurface) || record->targetPID != getpid())
        return MacWSScrollNative;
    BOOL began = (record->flags & MacWSInputFlagScrollBegan) != 0;
    BOOL momentum = (record->flags & MacWSInputFlagScrollMomentum) != 0;
    if (began && !momentum)
        return MacWSChromiumRendererHit(window, point)
            ? MacWSScrollChromiumRenderer : MacWSScrollNative;

    // Inherit the latch only for continuation of this exact object, window
    // number and source, including an explicitly announced momentum handoff.
    if (window != sessionWindow || session.windowNumber != windowNumber ||
        session.source != record->source) return MacWSScrollNative;
    if (began) return session.awaitingMomentum
        ? MacWSScrollChromiumRenderer : MacWSScrollNative;
    if (session.awaitingMomentum || session.momentum != momentum ||
        !(record->flags & (MacWSInputFlagScrollChanged | MacWSInputFlagScrollEnded |
                            MacWSInputFlagScrollCancelled))) return MacWSScrollNative;
    return MacWSScrollChromiumRenderer;
}
