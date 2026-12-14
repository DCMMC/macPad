"""Replay AppKit responder and gesture ownership using the production policy."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPAT = ROOT / 'libmachook/Compatibility'


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple Objective-C runtime')
class ChromiumScrollPolicy(unittest.TestCase):
    def test_window_and_session_ownership(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'test'
            subprocess.run(['clang', '-Wall', '-Wextra', '-Werror', '-fobjc-arc',
                            '-I', str(ROOT / 'include'), '-I', str(COMPAT),
                            '-framework', 'Foundation', '-framework', 'CoreGraphics',
                            str(COMPAT / 'MacWSCatalystInputPolicy.m'),
                            '-x', 'objective-c', '-', '-o', str(binary)],
                           input=PROBE, text=True, check=True)
            subprocess.run([str(binary)], check=True, timeout=5)


PROBE = r'''
#import "MacWSScrollInputPolicy.h"
#include <assert.h>

// No WindowServer or real user windows. Expose only the AppKit API used by
// the route detector and count every hitTest: call.
@interface NSView : NSObject
@property(nonatomic, weak) id window;
@property(nonatomic, strong) NSView *superview;
@property(nonatomic, strong) NSView *hit;
@property(nonatomic) CGPoint origin;
@property(nonatomic) unsigned calls;
@end

@implementation NSView
- (CGRect)bounds { return CGRectMake(0, 0, 100, 100); }
- (CGPoint)convertPoint:(CGPoint)p fromView:(id)view {
    assert(!view);
    return CGPointMake(p.x - self.origin.x, p.y - self.origin.y);
}
- (NSView *)hitTest:(CGPoint)p {
    self.calls++;
    assert(p.x == 25 && p.y == 26); // parent coordinates
    return self.hit;
}
- (void)scrollWheel:(id)event { (void)event; }
- (BOOL)isDescendantOf:(NSView *)parent { return self == parent || self.superview == parent; }
@end

@interface NSWindow : NSObject
@property(nonatomic, strong) NSView *contentView;
@end
@implementation NSWindow
- (void)_willBeginViewScrolling {}
- (void)_didEndViewScrolling {}
- (void)_latchViewForScrollEvent:(id)event { (void)event; }
@end
@interface ElectronNSWindow : NSWindow @end
@implementation ElectronNSWindow @end
@interface ElectronSubclass : ElectronNSWindow @end
@implementation ElectronSubclass @end
@interface _UINSWindow : NSWindow @end
@implementation _UINSWindow @end
@interface RenderWidgetHostViewCocoa : NSView @end
@implementation RenderWidgetHostViewCocoa
- (void)scrollWheel:(id)event { (void)event; }
@end
@interface RendererSubclass : RenderWidgetHostViewCocoa @end
@implementation RendererSubclass @end
@interface OtherHandler : RenderWidgetHostViewCocoa @end
@implementation OtherHandler
- (void)scrollWheel:(id)event { (void)event; }
@end
@interface SimilarRenderWidgetHostViewCocoa : NSView @end
@implementation SimilarRenderWidgetHostViewCocoa @end

int main(void) {
  @autoreleasepool {
    NSWindow *window = [NSWindow new], *other = [NSWindow new];
    NSView *content = [NSView new], *renderer = [RendererSubclass new];
    window.contentView = content;
    content.window = window;
    content.origin = CGPointMake(10, 20);
    content.superview = [NSView new];
    content.superview.origin = CGPointMake(5, 5);
    content.hit = renderer;
    renderer.window = window;
    renderer.superview = content;
    CGPoint point = CGPointMake(30, 31);
    MacWSInputRecord event = {
        .kind = MacWSInputKindScroll, .flags = MacWSInputFlagScrollBegan,
        .source = MacWSInputSourceFinger, .targetPID = getpid(),
        .sceneID = MacWSInputSceneForWindow(7, 0)
    };
    MacWSChromiumScrollSession session = {0};
    #define ROUTE(w, n, old) MacWSResolveScrollRoute(&event, w, n, point, old, session)
    assert(ROUTE(window, 7, nil) == MacWSScrollChromiumRenderer);
    assert(content.calls == 1);
    session.windowNumber = 7;
    session.source = event.source;
    event.flags = MacWSInputFlagScrollChanged;
    point = CGPointMake(999, 999); // the latched responder remains authoritative
    for (int i = 0; i < 100; ++i)
        assert(ROUTE(window, 7, window) == MacWSScrollChromiumRenderer);
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    assert(ROUTE(window, 7, other) == MacWSScrollNative);
    assert(ROUTE(window, 8, window) == MacWSScrollNative);
    event.source = MacWSInputSourceIndirectPointer;
    assert(ROUTE(window, 7, window) == MacWSScrollNative);
    event.source = MacWSInputSourceFinger;
    event.flags = MacWSInputFlagScrollEnded | MacWSInputFlagScrollWillMomentum;
    assert(ROUTE(window, 7, window) == MacWSScrollChromiumRenderer);
    event.flags = MacWSInputFlagScrollBegan | MacWSInputFlagScrollMomentum;
    assert(ROUTE(window, 7, window) == MacWSScrollNative);
    session.awaitingMomentum = YES;
    assert(ROUTE(window, 7, window) == MacWSScrollChromiumRenderer);
    session.awaitingMomentum = NO;
    session.momentum = YES;
    event.flags = MacWSInputFlagScrollCancelled | MacWSInputFlagScrollMomentum;
    assert(ROUTE(window, 7, window) == MacWSScrollChromiumRenderer);
    assert(content.calls == 1);

    event.flags = MacWSInputFlagScrollBegan;
    assert(ROUTE(window, 7, window) == MacWSScrollNative); // outside client bounds
    point = CGPointMake(30, 31);
    event.source = MacWSInputSourceVNC;
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    event.source = MacWSInputSourceIndirectPointer;
    event.targetPID++;
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    event.targetPID--;
    event.flags |= MacWSInputFlagGlobalSystemSurface;
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    event.flags = MacWSInputFlagScrollBegan;
    event.kind = MacWSInputKindMagnify;
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    event.kind = MacWSInputKindScroll;
    assert(content.calls == 1);

    renderer.window = other;
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    renderer.window = window;
    renderer.superview = nil;
    assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    for (NSView *v in @[[NSView new], [OtherHandler new],
                         [SimilarRenderWidgetHostViewCocoa new]]) {
        v.window = window;
        v.superview = content;
        content.hit = v;
        assert(ROUTE(window, 7, nil) == MacWSScrollNative);
    }
    content.hit = renderer;
    renderer.superview = content;
    assert(ROUTE(window, 7, nil) == MacWSScrollChromiumRenderer);
    assert(ROUTE([ElectronSubclass new], 7, nil) == MacWSScrollElectron);
    NSWindow *catalyst = [_UINSWindow new];
    catalyst.contentView = [NSView new];
    assert(ROUTE(catalyst, 7, nil) == MacWSScrollCatalyst);
    point = CGPointMake(-10, -10);
    assert(ROUTE(catalyst, 7, nil) == MacWSScrollNative);
  }
}
'''


if __name__ == '__main__':
    unittest.main()
