"""Exercise one private LaunchServices registration, update and restore on macOS."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
LSREGISTER = Path("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
                  "LaunchServices.framework/Support/lsregister")

# Redirect only the library directory. Keep the lock, UID, manifest checks,
# registration and exact-path verification in the production entry point.
PROBE = r"""
#import "macws_user_app_path.h"
#undef MACWS_USER_APP_ROOT
#define MACWS_USER_APP_ROOT TRIAL_LIBRARY
#import "MacWSUserCatalog.h"

int main(int argc, const char **argv) { @autoreleasepool {
    if (argc != 5) return 64;
    NSString *path = @(argv[2]);
    if (!strcmp(argv[1], "copies")) {
        NSString *identifier = [NSBundle bundleWithPath:path].bundleIdentifier;
        if (!identifier.length) return 1;
        NSURL *preferred = [NSWorkspace.sharedWorkspace
            URLForApplicationWithBundleIdentifier:identifier];
        for (int i = 2; i <= 4; ++i) {
            NSString *candidate = @(argv[i]);
            printf("copy-%d preferred=%d registered=%d\n", i - 2,
                MacWSMatchesAppDirectory(candidate, preferred.path), MacWSHasAppRecord(identifier, candidate));
        }
        return 0;
    }
    BOOL write = !strcmp(argv[1], "register");
    int status = MacWSUserCatalog(path, write);
    if (write || status) return status;
    NSURL *app = [NSURL fileURLWithPath:path isDirectory:YES];
    // Check both the user-facing candidates and the exact app's role. The
    // result for a sibling with the same bundle ID cannot satisfy either.
    for (int i = 3; i < argc; ++i) {
        NSURL *file = [NSURL fileURLWithPath:@(argv[i])];
        NSArray *apps = [NSWorkspace.sharedWorkspace URLsForApplicationsToOpenURL:file];
        Boolean accepts = false;
        OSStatus error = LSCanURLAcceptURL((__bridge CFURLRef)file, (__bridge CFURLRef)app,
                                             kLSRolesEditor, kLSAcceptDefault, &accepts);
        if (error) return 1;
        printf("document-%d listed=%d editor=%d\n", i - 3, [apps containsObject:app], accepts);
    }
    return 0;
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and os.getuid() == os.geteuid() == 501
                     and shutil.which("clang") and LSREGISTER.is_file(),
                     "macOS login session with UID 501 and LaunchServices required")
class UserCatalogRefresh(unittest.TestCase):
    def test_same_path_and_timestamp_replace_document_claims_for_exact_copy(self):
        # LaunchServices may omit bundles in the system temp folder from
        # NSWorkspace results. Use a private temporary directory in this login.
        with tempfile.TemporaryDirectory(prefix="MacWSCatalog-", dir=Path.home()) as tmp:
            library = Path(tmp).resolve()
            tool = library / "probe"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-framework", "AppKit", "-framework", "CoreServices",
                            "-I", ROOT / "macwsworkspacectl", "-I", ROOT / "include",
                            f'-DTRIAL_LIBRARY="{library}/"', "-Wall", "-Wextra", "-Werror",
                            "-o", tool], input=PROBE, text=True, check=True)
            token = uuid.uuid4().hex[:16]
            identifier = f"org.macpad.trial.t{token}"
            documents = [library / f"sample.z{token}{suffix}" for suffix in ("a", "b")]
            for doc in documents:
                doc.write_text("Temporary editor document\n", encoding="utf-8")

            def bundle(app, document):
                executable = app / "Contents/MacOS/Trial"
                executable.parent.mkdir(parents=True)
                executable.write_bytes(b"#!/bin/sh\nexit 1\n")  # Never launched.
                executable.chmod(0o700)
                extension = document.suffix[1:]
                uti = f"{identifier}.{extension}"
                info = dict(CFBundleName=app.stem, CFBundleIdentifier=identifier,
                            CFBundleExecutable="Trial", CFBundlePackageType="APPL",
                            CFBundleVersion="23", CFBundleShortVersionString="1.0",
                            CFBundleDocumentTypes=[dict(CFBundleTypeName="Trial document",
                                CFBundleTypeRole="Editor", LSHandlerRank="Alternate",
                                LSItemContentTypes=[uti])],
                            UTExportedTypeDeclarations=[dict(UTTypeIdentifier=uti,
                                UTTypeConformsTo=["public.data"],
                                UTTypeTagSpecification={"public.filename-extension": [extension]})])
                (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
                os.utime(app, (1700000000, 1700000000))

            def probe(operation, app):
                # A new reader for each observation, as in hostd.
                return subprocess.run([tool, operation, app, *documents], text=True,
                                      stdout=subprocess.PIPE, timeout=8, check=True).stdout

            def check(app, expected):
                output = probe("verify", app)
                for i in range(2):
                    yes = int(i == expected)
                    self.assertIn(f"document-{i} listed={yes} editor={yes}", output)

            user = library / "Café Editor.app"
            sibling = library / "Workspace Editor.app"
            backup = library / ".previous"
            try:
                for app in (sibling, user):
                    bundle(app, documents[0])
                    probe("register", app)
                # The URL database and provider filenames can differ in
                # canonical spelling, even when both identify one directory.
                for form in ("NFC", "NFD"):
                    alias = user.with_name(unicodedata.normalize(form, user.name))
                    result = subprocess.run(
                        [tool, "copies", alias, user, user.with_name("CAFÉ Editor.app")],
                        text=True, capture_output=True, check=True, timeout=8).stdout
                    self.assertRegex(result, r"copy-0 preferred=. registered=1")
                    self.assertRegex(result, r"copy-2 preferred=. registered=0")
                # Both records must survive live desktop verification. The
                # single-result API can identify only one preferred copy.
                copies = subprocess.check_output(
                    [tool, "copies", sibling, user, library / "Absent.app"],
                    text=True, timeout=8).splitlines()
                self.assertCountEqual([line.split(" ", 1)[1] for line in copies[:2]],
                                      ["preferred=1 registered=1", "preferred=0 registered=1"])
                self.assertEqual(copies[2], "copy-2 preferred=0 registered=0")
                check(user, 0)
                check(sibling, 0)

                user.rename(backup)
                bundle(user, documents[1])
                probe("register", user)
                check(user, 1)
                check(sibling, 0)

                user.rename(library / ".updated")
                backup.rename(user)
                probe("register", user)
                check(user, 0)
                check(sibling, 0)
            finally:
                # Unregister only this trial's two exact URLs while they exist.
                for app in (user, sibling):
                    if app.exists():
                        subprocess.run([LSREGISTER, "-u", app], timeout=8, check=True)


if __name__ == "__main__":
    unittest.main()
