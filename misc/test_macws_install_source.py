"""Replay Control Center's coordinated installer prompts using local Foundation."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

LAUNCH = Path(__file__).resolve().parents[1] / "MacWSHost/Launch"


class InstallSource(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Requires Foundation")
    def test_real_coordinator_and_file_replacement_between_prompts(self):
        program = r"""
#import "MacWSInstallSource.h"
#include <assert.h>
#include <fcntl.h>
#include <unistd.h>

static void Write(NSURL *url, NSString *value, BOOL atomic) {
    assert([value writeToURL:url atomically:atomic encoding:NSUTF8StringEncoding error:NULL]);
}

static void Changed(NSURL *url, NSArray *reviewed, BOOL english) {
    assert(reviewed);
    NSDictionary *result = MacWSCoordinatedInstall(url, &reviewed, english, ^NSDictionary *(NSURL *unused) {
        (void)unused;
        assert(0 && "changed input reached installer");
        return nil;
    });
    assert(!reviewed && result.count == 1);
    assert([result[@"error"] containsString:english ? @"Choose it again" : @"重新选择"]);
    assert(![result[@"error"] containsString:url.lastPathComponent]);
}

int main(int argc, const char *argv[]) { @autoreleasepool {
    assert(argc == 2);
    NSURL *folder = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]] isDirectory:YES];
    NSURL *file = [folder URLByAppendingPathComponent:@"-文件 Café.zip"];
    NSURL *alias = [folder URLByAppendingPathComponent:@"alias.zip"];
    NSURL *app = [folder URLByAppendingPathComponent:@"Editor.app" isDirectory:YES];
    NSDictionary *choices = @{@"choices": @[@"A.app", @"B.app"]};
    NSDictionary *license = @{@"licenseReview": @{@"token": @"preview"}};
    NSDictionary *update = @{@"update": @"proposal"};
    NSDictionary *done = @{@"installed": @YES};
    NSArray *reviewed = nil;
    Write(file, @"123", YES);
    assert(link(file.path.UTF8String, alias.path.UTF8String) == 0);
    for (NSDictionary *prompt in @[choices, license, update]) {
        NSDictionary *result = MacWSCoordinatedInstall(file, &reviewed, NO, ^NSDictionary *(NSURL *url) {
            assert([file.path isEqual:url.path]);
            return prompt;
        });
        assert(result == prompt && reviewed.count);
        Changed(alias, reviewed, NO); // Same inode and dates, different coordinated path.
    }
    assert(unlink(alias.path.UTF8String) == 0);
    Changed(file, reviewed, YES); // ctime changed.
    for (NSDictionary *prompt in @[choices, license, update]) {
        reviewed = nil; // Explicit primary action begins a new review.
        assert(MacWSCoordinatedInstall(file, &reviewed, YES,
               ^NSDictionary *(NSURL *url) { (void)url; return prompt; }) == prompt);
        Write(file, @"123", YES); // Atomic replacement at the same path, same content.
        Changed(file, reviewed, YES);
    }
    NSArray *saved = MacWSInstallSourceIdentity(file);
    struct stat st;
    assert(lstat(file.path.UTF8String, &st) == 0);
    struct timespec times[2] = {st.st_atimespec, st.st_mtimespec};
    times[1].tv_nsec ^= 1;
    assert(utimensat(AT_FDCWD, file.path.UTF8String, times, 0) == 0);
    Changed(file, saved, NO);
    saved = MacWSInstallSourceIdentity(file);
    Write(file, @"456", NO);
    assert(utimensat(AT_FDCWD, file.path.UTF8String, times, 0) == 0);
    Changed(file, saved, NO);

    // Reject a changed source before presenting any intermediate response.
    for (NSDictionary *prompt in @[choices, license, update]) {
        reviewed = nil;
        NSDictionary *result = MacWSCoordinatedInstall(file, &reviewed, NO, ^NSDictionary *(NSURL *url) {
            Write(url, @"replacement", YES);
            return prompt;
        });
        assert(!reviewed && result[@"error"] && result.count == 1);
    }
    // A terminal success already committed by the helper stays authoritative.
    reviewed = MacWSInstallSourceIdentity(file);
    NSDictionary *result = MacWSCoordinatedInstall(file, &reviewed, NO, ^NSDictionary *(NSURL *url) {
        Write(url, @"after commit", YES);
        return done;
    });
    assert(!reviewed && result == done);
    saved = MacWSInstallSourceIdentity(file);
    assert(rename(file.path.UTF8String, alias.path.UTF8String) == 0);
    Changed(file, saved, NO);
    assert(symlink(alias.path.UTF8String, file.path.UTF8String) == 0);
    Changed(file, saved, NO);
    assert(!MacWSInstallSourceIdentity(file));
    assert(unlink(file.path.UTF8String) == 0);
    assert(mkdir(file.path.UTF8String, 0700) == 0);
    Changed(file, saved, NO);

    // Directory imports continue to use the importer's whole-tree review.
    assert(mkdir(app.path.UTF8String, 0700) == 0);
    assert(MacWSCoordinatedInstall(app, &reviewed, NO,
           ^NSDictionary *(NSURL *url) { (void)url; return update; }) == update);
    Write([app URLByAppendingPathComponent:@"Item"], @"directory content", YES);
    assert(MacWSCoordinatedInstall(app, &reviewed, NO,
           ^NSDictionary *(NSURL *url) { (void)url; return done; }) == done);
    assert(!reviewed);
    return 0;
} }
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "review"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-fblocks",
                            "-Wall", "-Wextra", "-Werror", "-framework", "Foundation",
                            "-I", LAUNCH, "-o", exe], input=program, text=True, check=True)
            subprocess.run([exe, Path(tmp).resolve()], timeout=15, check=True)

    def test_ui_preserves_identity_across_every_prompt_only(self):
        source = (LAUNCH / "MacWSAppInstaller.m").read_text()
        picker = source.split("didPickDocumentsAtURLs:")[1].split("- (void)closeSheet")[0]
        primary = source.split("- (void)proceed {")[1].split("- (void)installSelection:")[0]
        self.assertIn("_reviewedSource = nil;", picker)
        self.assertLess(primary.index("_reviewedSource = nil;"), primary.index("installSelection:nil"))
        work = source.split("- (void)installSelection:")[1].split("- (void)showResult:")[0]
        self.assertLess(work.index("expected = _reviewedSource"), work.index("dispatch_async("))
        self.assertIn("MacWSCoordinatedInstall(source, &reviewed", work)
        self.assertIn("MacWSRunInstaller(url, selection, token, accepted, english)", work)
        self.assertLess(work.index("self->_reviewedSource = reviewed"), work.index("[self showResult:"))
        response = source.split("- (void)showResult:")[1]
        self.assertNotIn("_reviewedSource = nil", response)
        for callback in ("selection update:nil", "choice update:nil", "selection update:proposal"):
            self.assertIn("[self installSelection:" + callback + "]", response)
