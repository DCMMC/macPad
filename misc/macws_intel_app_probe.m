// Build with -arch x86_64 -mmacosx-version-min=12.0 -fobjc-arc -framework AppKit.
// Exercise the ordinary import, resource lookup and AppKit event loop.
#import <AppKit/AppKit.h>

@interface IntelProbe : NSObject <NSApplicationDelegate>
@property(nonatomic, strong) NSWindow *window;
@property(nonatomic, strong) NSTextField *label;
@property(nonatomic) NSUInteger clicks;
@end

@implementation IntelProbe
- (void)pressed:(id)sender {
    self.clicks++;
    self.label.stringValue = [NSString stringWithFormat:@"Intel app  •  %lu clicks",
        (unsigned long)self.clicks];
    fprintf(stderr, "IntelProbe input=%lu\n", (unsigned long)self.clicks);
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSString *path = [NSBundle.mainBundle pathForResource:@"Welcome" ofType:@"txt"];
    NSString *text = path ? [NSString stringWithContentsOfFile:path
        encoding:NSUTF8StringEncoding error:NULL] : nil;
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 480, 220)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"macPad Intel · x86_64";
    self.label = [NSTextField labelWithString:text ?: @"Bundle resource missing"];
    self.label.frame = NSMakeRect(14, 123, 452, 50);
    self.label.font = [NSFont systemFontOfSize:26];
    self.label.alignment = NSTextAlignmentCenter;
    [self.window.contentView addSubview:self.label];
    NSButton *button = [NSButton buttonWithTitle:@"Count click"
        target:self action:@selector(pressed:)];
    button.frame = NSMakeRect(155, 48, 170, 42);
    [self.window.contentView addSubview:button];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    fprintf(stderr, "IntelProbe ready window=%ld resource=%d\n",
        (long)self.window.windowNumber, text != nil);
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    return YES;
}
@end

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        IntelProbe *app __attribute__((objc_precise_lifetime)) = [IntelProbe new];
        NSApp.delegate = app;
        [NSApp run];
    }
    return 0;
}
