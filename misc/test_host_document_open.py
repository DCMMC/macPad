"""Exercise document selection, provider access, and delayed opens without a device."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "MacWSHost"
SOURCE = (HOST / "main.m").read_text()
MODULE = (HOST / "Launch/MacWSDocumentOpen.m").read_text()


def section(source, start, end):
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


# Compile the real Files delegate, scope owner, routing, startup and import
# methods. Stand in for UIKit presentations and the asynchronous service edges.
DRIVER = r'''
#import <Foundation/Foundation.h>
#import "macws_control_protocol.h"
#include <assert.h>

#define MacWSLocalized(cn, en) (en)
#define MacWSControlCenterUsesEnglish() YES
#define UIViewController NSObject
#define UIDocumentPickerViewController NSObject
@protocol UIDocumentPickerDelegate
@end
static void AfterDismissal(id sheet, dispatch_block_t block) { block(); }

// DOCUMENT_INTERFACE
static void (^option)(MacWSDocumentAction);
static void (^selectApp)(NSString *);
static void (^imported)(NSString *, NSError *);
static void (^status)(NSDictionary *), (^started)(NSDictionary *);
static unsigned scopes, copies, installs, launches;
static NSDictionary *arguments;

// DOCUMENT_IMPLEMENTATION
+ (void)pickFrom:(id)presenter selected:(void (^)(MacWSDocumentOpen *))selected { abort(); }
- (void)offerFrom:(id)presenter english:(BOOL)english
           choose:(void (^)(MacWSDocumentAction))choose {
    assert(!option && scopes);
    option = choose;
}
@end

@interface ProviderURL : NSObject
@property(nonatomic, copy) NSString *pathExtension;
@end
@implementation ProviderURL
- (BOOL)isFileURL { return YES; }
- (NSString *)lastPathComponent { return [@"sample." stringByAppendingString:self.pathExtension]; }
- (BOOL)startAccessingSecurityScopedResource { ++scopes; return YES; }
- (void)stopAccessingSecurityScopedResource { assert(scopes); --scopes; }
@end

@interface MacWSAppCatalogPicker : NSObject
@end
@implementation MacWSAppCatalogPicker
+ (void)presentFrom:(id)owner query:(NSString *)query english:(BOOL)english
           document:(NSString *)document open:(void (^)(NSString *))open {
    assert(document.length && !selectApp && scopes);
    selectApp = open;
}
@end

@interface MacWSInteropClient : NSObject
@end
@implementation MacWSInteropClient
+ (void)importDocumentURL:(NSURL *)url completion:(void (^)(NSString *, NSError *))done {
    assert(scopes && url && !imported);
    ++copies;
    imported = done;
}
@end

@interface MacWSAppInstaller : NSObject
@end
@implementation MacWSAppInstaller
+ (BOOL)handlesURL:(NSURL *)url {
    return [@[@"zip", @"app", @"pkg", @"dmg"] containsObject:url.pathExtension.lowercaseString];
}
@end

@interface Controller : NSObject {
@public
    Controller *_controlClient, *_metalView, *_controlCenter;
    NSObject *_openRequest;
    uint64_t _operationRevision;
    BOOL _sceneDestructionRequested;
}
@end
@implementation Controller
- (void)fetchStatus:(void (^)(NSDictionary *))done { assert(!status); status = done; }
- (void)startWithExperimentalMode:(BOOL)experimental completion:(void (^)(NSDictionary *))done {
    assert(!experimental && !started); started = done;
}
- (void)cancelBootstrapTerminal {}
- (void)clearPendingApplicationWindow {}
- (void)setNotice:(NSString *)text success:(BOOL)success {}
- (void)releaseHardwareKeyboardState {}
- (id)appSearchField { return nil; }
- (void)resignFirstResponder {}
- (id)presentedViewController { return nil; }
- (Controller *)viewIfLoaded { return self; }
- (id)window { return self; }
- (void)presentAppInstaller:(NSURL *)url { assert(scopes); ++installs; }
- (void)runOperation:(NSString *)op arguments:(NSDictionary *)args {
    assert([op isEqualToString:@MACWS_CONTROL_OP_OPEN_DOCUMENTS]);
    assert([args[@MACWS_CONTROL_KEY_DOCUMENT_PATHS] isEqual:@[@"/import/UUID/sample.txt"]]);
    arguments = args;
    ++launches;
}
// HOST_METHODS
@end

// Clear a pending callback before invoking it, like a dismissed picker.
#define CALL(slot, ...) do { assert(slot); typeof(slot) block = slot; slot = nil; block(__VA_ARGS__); } while (0)

static void pick(Controller *host, NSURL *url) {
    NSObject *request = [NSObject new];
    [host beginOpenRequest:request];
    MacWSDocumentPickerDelegate *delegate = [MacWSDocumentPickerDelegate new];
    delegate.selected = ^(MacWSDocumentOpen *document) {
        [host routeDocument:document request:request shared:NO];
    };
    [delegate documentPicker:nil didPickDocumentsAtURLs:@[url]];
    assert(!delegate.selected);
    [delegate documentPicker:nil didPickDocumentsAtURLs:@[url]];
}

int main(void) { @autoreleasepool {
    Controller *host = [Controller new];
    host->_controlClient = [Controller new];
    ProviderURL *provider = [ProviderURL new];
    provider.pathExtension = @"txt";
    NSURL *url = (NSURL *)provider;
    NSString *app = @"/Users/mobile/Applications/Example.app";
    NSString *path = @"/import/UUID/sample.txt";

    MacWSDocumentPickerDelegate *delegate = [MacWSDocumentPickerDelegate new];
    delegate.selected = ^(MacWSDocumentOpen *document) { abort(); };
    [delegate documentPickerWasCancelled:nil];
    [delegate documentPicker:nil didPickDocumentsAtURLs:@[url]];
    delegate.selected = ^(MacWSDocumentOpen *document) { abort(); };
    [delegate documentPicker:nil didPickDocumentsAtURLs:@[url, url]];
    assert(!delegate.selected && !scopes);

    pick(host, url);
    assert(scopes == 1 && option && !status);
    option = nil;
    assert(!scopes);
    pick(host, url);
    CALL(option, MacWSDocumentChooseApp);
    assert(selectApp && !status && !copies && scopes == 1);
    selectApp = nil;
    assert(!scopes && !copies && !launches);

    // Choose an explicit app before the first delivery. Cold start.
    pick(host, url);
    CALL(option, MacWSDocumentChooseApp);
    CALL(selectApp, app);
    CALL(status, @{});
    assert(started && !copies && scopes == 1);
    CALL(started, @{@"ok":@YES});
    assert(!scopes && copies == 1);
    CALL(imported, path, nil);
    assert(launches == 1 && [arguments[@MACWS_CONTROL_KEY_APP_PATH] isEqual:app]);

    // Running workspace. Default handler, no implicit second attempt.
    pick(host, url);
    CALL(option, MacWSDocumentUseDefault);
    CALL(status, @{@"windowserver_running":@YES});
    assert(!started && !scopes && copies == 2);
    CALL(imported, path, nil);
    assert(launches == 2 && !arguments[@MACWS_CONTROL_KEY_APP_PATH]);

    pick(host, url);
    CALL(option, MacWSDocumentUseDefault);
    CALL(status, @{});
    CALL(started, @{@"ok":@NO});
    assert(!scopes && copies == 2);
    pick(host, url);
    CALL(option, MacWSDocumentUseDefault);
    CALL(status, @{@"connection_error":@YES});
    assert(!scopes && !started && copies == 2);

    // A newer request retires old chooser, startup and import callbacks.
    pick(host, url);
    CALL(option, MacWSDocumentChooseApp);
    [host beginOpenRequest:[NSObject new]];
    CALL(selectApp, app);
    assert(!scopes && !status);
    [host openExternalDocumentURL:url batch:[NSObject new]];
    CALL(status, @{});
    [host beginOpenRequest:[NSObject new]];
    CALL(started, @{@"ok":@YES});
    assert(!scopes && copies == 2);
    [host openExternalDocumentURL:url batch:[NSObject new]];
    CALL(status, @{@"windowserver_running":@YES});
    [host beginOpenRequest:[NSObject new]];
    CALL(imported, path, nil);
    assert(!scopes && copies == 3 && launches == 2);

    // Multiple Files items from one scene delivery keep their common request.
    NSObject *batch = [NSObject new];
    [host openExternalDocumentURL:url batch:batch];
    CALL(status, @{@"windowserver_running":@YES});
    [host openExternalDocumentURL:url batch:batch];
    CALL(imported, path, nil);
    CALL(status, @{@"windowserver_running":@YES});
    CALL(imported, path, nil);
    assert(!scopes && copies == 5 && launches == 4 && !option);

    provider.pathExtension = @"ZIP";
    [host openExternalDocumentURL:url batch:[NSObject new]];
    assert(option && !installs);
    CALL(option, MacWSDocumentInstallApp);
    assert(installs == 1 && !scopes && !status);
    pick(host, url);
    CALL(option, MacWSDocumentUseDefault);
    CALL(status, @{@"windowserver_running":@YES});
    CALL(imported, nil, [NSError errorWithDomain:@"import" code:1 userInfo:nil]);
    assert(!scopes && copies == 6 && launches == 4);
    provider.pathExtension = @"pkg";
    pick(host, url);
    assert(installs == 2 && !option && !scopes && !status);
} }
'''


class DocumentOpen(unittest.TestCase):
    def test_files_picker_and_control_center(self):
        shell = (HOST / "ControlCenter/MacWSControlCenter.m").read_text()
        for item in ('@selector(chooseDocument)', '@"open-document"', '打开文稿…', 'Open Document…',
                     '_openDocumentButton.enabled = canLaunch', '_openDocumentButton.enabled = NO'):
            self.assertIn(item, shell)
        self.assertIn('initForOpeningContentTypes:@[UTTypeData] asCopy:NO', MODULE)
        self.assertIn('picker.allowsMultipleSelection = NO', MODULE)
        self.assertIn('if (zip) add(', MODULE)
        self.assertNotIn('importDocumentURL:', MODULE)
        action = section(SOURCE, '- (void)chooseDocument {', '- (void)launchApplicationIdentifier:')
        self.assertIn('routeDocument:document request:request shared:NO', action)
        self.assertEqual(action.count('importDocumentURL:'), 1)
        self.assertEqual(action.count('runOperation:@MACWS_CONTROL_OP_OPEN_DOCUMENTS'), 1)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "requires Foundation")
    def test_real_picker_callbacks_scope_and_delivery(self):
        interface = section((HOST / "Launch/MacWSDocumentOpen.h").read_text(),
                            'typedef NS_ENUM', 'NS_ASSUME_NONNULL_END')
        implementation = section(MODULE, '@interface MacWSDocumentPickerDelegate', '+ (void)pickFrom:')
        methods = section(SOURCE, '- (void)beginOpenRequest:', '- (void)openGuestAppPath:')
        methods += section(SOURCE, '- (void)openExternalDocumentURL:(NSURL *)url batch:(NSObject *)batch {',
                           '- (void)launchApplicationIdentifier:')
        driver = DRIVER.replace('// DOCUMENT_INTERFACE', interface)
        driver = driver.replace('// DOCUMENT_IMPLEMENTATION', implementation)
        driver = driver.replace('// HOST_METHODS', methods)
        with tempfile.TemporaryDirectory() as directory:
            replay = Path(directory) / 'replay'
            subprocess.run(['clang', '-fobjc-arc', '-framework', 'Foundation', '-I', ROOT / 'include',
                            '-x', 'objective-c', '-', '-o', replay], text=True, input=driver, check=True)
            subprocess.run([replay], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
