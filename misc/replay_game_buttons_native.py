#!/usr/bin/env python3
"""Bounded macOS CGEvent/NSEvent replay of the production game-input blocks.

Creates one temporary AppKit window and closes it. This verifies the actual
factory, state bridge and dispatch code on the development Mac, not physical
iPad input, a game's input loop or target Ventura private-ivar acceptance.
"""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def block(source: str, anchor: str) -> str:
    start = source.index(anchor)
    opening = source.index("{", start)
    depth = 1
    # The selected blocks contain no brace-bearing string literals/comments.
    cursor = opening + 1
    while depth:
        if source[cursor] == "{":
            depth += 1
        elif source[cursor] == "}":
            depth -= 1
        cursor += 1
    return source[start:cursor]


def main() -> None:
    source = (ROOT / "libmachook/AppInputBridge.m").read_text()
    factory = block(source, "static id MacWSCreateAppRelativePointerEvent(")
    sender = block(source, "static void MacWSSendMouseEventWithStateBridge(")
    motion = block(source, "    if (record.kind == MacWSInputKindRelativePointer) {")
    buttons = block(source, "    if (record.kind == MacWSInputKindGameButtons) {")
    prelude = r'''
#import <AppKit/AppKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <assert.h>
#include <dlfcn.h>
#include <stdatomic.h>
#include "macws_game_buttons.h"
typedef CGEventRef MacWSCGEventRef;
typedef CGEventRef (*MacWSCreateMouseCGEvent)(CGEventSourceRef,uint32_t,CGPoint,uint32_t);
typedef void (*MacWSSetCGEventLocation)(CGEventRef,CGPoint);
typedef CGPoint (*MacWSGetCGEventLocation)(CGEventRef);
typedef void (*MacWSSetCGEventFlags)(CGEventRef,CGEventFlags);
typedef void (*MacWSSetCGEventTimestamp)(CGEventRef,uint64_t);
typedef void (*MacWSSetCGEventIntegerField)(CGEventRef,uint32_t,int64_t);
typedef id (*MacWSEventFromCGEvent)(id,SEL,CGEventRef);
typedef id (*MacWSMsgID)(id,SEL);
typedef NSInteger (*MacWSMsgInteger)(id,SEL);
typedef CGPoint (*MacWSMsgPoint)(id,SEL);
typedef double (*MacWSMsgDouble)(id,SEL);
typedef void (*MacWSSendEvent)(id,SEL,id);
static BOOL MacWSGamePointerDiagnosticsEnabled(void) { return NO; }
static void MacWSMarkProcessLocalMouseEvent(id event) { (void)event; }
static _Atomic(uint32_t) MacWSAppInputGameButtons;
static uint32_t MacWSAppInputGameButtonsWindow;
static BOOL MacWSAppInputRFBTrackingActive;
static NSUInteger MacWSAppInputRFBTrackingButtons;
static CGPoint MacWSAppInputPersistentMouseLocation;
static BOOL MacWSAppInputPersistentMouseLocationValid;
@interface ReplaySink : NSObject { @public NSUInteger counts[32]; BOOL primaryDown; }
- (void)sendEvent:(NSEvent *)event;
@end
@implementation ReplaySink
- (void)sendEvent:(NSEvent *)event {
    assert(event.type < 32); counts[event.type]++;
    CGEventRef cg=event.CGEvent;
    assert(cg && (NSUInteger)CGEventGetType(cg)==(NSUInteger)event.type);
    if (event.type >= 1 && event.type <= 4) {
        NSInteger button=event.type >= 3 ? 1 : 0;
        assert(event.buttonNumber==button);
        assert(CGEventGetIntegerValueField(cg,kCGMouseEventButtonNumber)==button);
    }
    NSPoint screen=[event.window convertPointToScreen:event.locationInWindow];
    NSRect frame=NSScreen.mainScreen.frame;
    CGPoint global=CGEventGetLocation(cg);
    assert(fabs(global.x-screen.x)<=0.5);
    assert(fabs(global.y-(NSMaxY(frame)-screen.y))<=0.5);
    if (event.type == NSEventTypeLeftMouseDown) {
        assert(!primaryDown); primaryDown=YES;
        assert(atomic_load(&MacWSAppInputGameButtons) & 1);
        assert(event.clickCount == 1);
    }
    if (event.type == NSEventTypeLeftMouseUp) {
        assert(primaryDown); primaryDown=NO;
        assert(!(atomic_load(&MacWSAppInputGameButtons) & 1));
    }
}
@end
'''
    delivery = r'''
static void Deliver(MacWSInputRecord record, id application, NSWindow *window) {
    Class eventClass = [NSEvent class];
    NSInteger windowNumber = window.windowNumber;
    CGRect screenFrame = NSScreen.mainScreen.frame;
    CGPoint windowPoint = {100,100};
    CGPoint screenPoint = [window convertPointToScreen:windowPoint];
'''
    trial = r'''
int main(void) { @autoreleasepool {
    [NSApplication sharedApplication];
    NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(100,100,640,480)
        styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO];
    if (!getenv("MACWS_REPLAY_OFFSCREEN")) [window orderFront:nil];
    assert(window.windowNumber > 0);
    ReplaySink *sink = [ReplaySink new];
    MacWSInputRecord record = {.magic=MACWS_INPUT_MAGIC,.version=10,
        .kind=MacWSInputKindGameButtons,.sceneID=MacWSInputSceneForWindow(17,0),
        .targetPID=123,.source=MacWSInputSourceIndirectPointer,.frameWidth=640,
        .frameHeight=480,.x=320,.y=240,.buttons=1,.timestamp=1};
    Deliver(record,sink,window);
    assert(sink->counts[NSEventTypeLeftMouseDown] == 1);
    assert(sink->counts[NSEventTypeLeftMouseUp] == 0);
    for (unsigned i=0; i<120; i++) {
        MacWSInputRecord motion=record;
        motion.kind=MacWSInputKindRelativePointer; motion.pressure=2; motion.altitude=-1;
        Deliver(motion,sink,window);
        assert(atomic_load(&MacWSAppInputGameButtons)==1);
    }
    record.buttons=3;Deliver(record,sink,window);
    record.buttons=2;Deliver(record,sink,window);
    record.buttons=0;Deliver(record,sink,window);
    record.source=MacWSInputSourceFinger;
    record.buttons=1;Deliver(record,sink,window);
    assert(atomic_load(&MacWSAppInputGameButtons)==1);
    record.buttons=0;Deliver(record,sink,window);
    assert(atomic_load(&MacWSAppInputGameButtons)==0);
    assert(sink->counts[NSEventTypeLeftMouseDown]==2);
    assert(sink->counts[NSEventTypeLeftMouseUp]==2);
    assert(sink->counts[NSEventTypeRightMouseDown]==1);
    assert(sink->counts[NSEventTypeRightMouseUp]==1);
    assert(sink->counts[NSEventTypeMouseMoved]==120);
    for (unsigned source=0; source<2; source++) {
        record.source=source ? MacWSInputSourceFinger : MacWSInputSourceIndirectPointer;
        for (unsigned i=0; i<120; i++) {
            record.timestamp=2.0 + source*12.0 + i*0.05;
            record.buttons=1;Deliver(record,sink,window);
            Deliver(record,sink,window); // an identical snapshot adds no edge
            record.timestamp+=0.01;
            record.buttons=0;Deliver(record,sink,window);
            Deliver(record,sink,window);
        }
    }
    assert(sink->counts[NSEventTypeLeftMouseDown]==242);
    assert(sink->counts[NSEventTypeLeftMouseUp]==242);
    assert(!sink->primaryDown && atomic_load(&MacWSAppInputGameButtons)==0);
    puts("GAME-CLICK-BURST pointer=120/120 finger=120/120 duplicate-edges=0 click-count=1 ordered=YES PASS");
    [window orderOut:nil]; [window close];
    puts("GAME-BUTTON-REPLAY primary=2/2 secondary=1/1 motion=120 held-through-motion=YES final-mask=0 PASS");
    return 0;
} }
'''
    program = prelude + factory + "\n" + sender + "\n" + delivery + motion + buttons + "\n}\n" + trial
    with tempfile.TemporaryDirectory(prefix="macws-game-button-replay-") as directory:
        path = Path(directory)
        (path / "replay.m").write_text(program)
        subprocess.run(["cc", "-fno-objc-arc", "-std=gnu11", "-Wall", "-Wextra",
                        "-I" + str(ROOT / "include"), str(path / "replay.m"),
                        "-framework", "AppKit", "-framework", "CoreGraphics",
                        "-o", str(path / "replay")], check=True)
        subprocess.run([str(path / "replay")], check=True, timeout=15)
        subprocess.run([str(path / "replay")], check=True, timeout=15,
                       env={**os.environ, "MACWS_REPLAY_OFFSCREEN": "1"})


if __name__ == "__main__":
    main()
