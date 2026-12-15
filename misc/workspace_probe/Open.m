#import <AppKit/AppKit.h>
#include <unistd.h>

// Only exercise our private test bundle. Request the exact copy and leave
// keyboard focus, other windows and recent documents untouched.
int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 3 || !geteuid()) return 64;
        NSURL *url = [NSURL fileURLWithPath:@(argv[1]) isDirectory:YES].URLByResolvingSymlinksInPath;
        NSString *identifier = @(argv[2]);
        if (![identifier hasPrefix:@"org.macpad.WorkspaceProbe."] ||
            ![[NSBundle bundleWithURL:url].bundleIdentifier isEqualToString:identifier]) return 65;
        NSWorkspaceOpenConfiguration *config = NSWorkspaceOpenConfiguration.configuration;
        config.activates = NO;
        config.addsToRecentItems = NO;
        config.promptsUserIfNeeded = NO;
        config.allowsRunningApplicationSubstitution = NO;
        config.arguments = @[@"--unattended"];
        [NSWorkspace.sharedWorkspace openApplicationAtURL:url configuration:config
            completionHandler:^(NSRunningApplication *app, NSError *error) {
                if (error || ![identifier isEqualToString:app.bundleIdentifier] ||
                    ![app.bundleURL.URLByResolvingSymlinksInPath isEqual:url] ||
                    app.processIdentifier <= 1) {
                    NSError *cause = error.userInfo[NSUnderlyingErrorKey];
                    fprintf(stderr, "workspace-probe open-error=%ld domain=%s cause=%ld\n",
                            (long)error.code, error.domain.UTF8String ?: "identity", (long)cause.code);
                    exit(1);
                }
                printf("%d\n", app.processIdentifier);
                exit(0);
            }];
        dispatch_main();
    }
}
