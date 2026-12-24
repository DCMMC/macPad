"""HOI4 launcher fixtures with fake depots, no account, game or translator."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "layout/usr/macOS/bin"
CTL = ROOT / "macwsworkspacectl"

DRIVER = r"""
#import "MacWSHOI4Settings.h"
int main(int argc, char **argv) { @autoreleasepool {
    NSString *root = @(argv[1]);
    NSString *apps = [root stringByAppendingPathComponent:@"Steam Apps"];
    NSString *profile = [root stringByAppendingPathComponent:@"Documents/Paradox/HOI IV"];
    HOIProfile *p = [HOIProfile new];
    NSString *error = [p loadSteamApps:apps profile:profile];
    if (error) return 2;
    printf("%s %s %lu %ld %lu\n", p.version.UTF8String, p.language.UTF8String,
        (unsigned long)p.options.count, p.mods ? (long)p.mods.count : -1L, (unsigned long)p.skipped);
    for (HOIMod *mod in p.mods) printf("%s %d\n", mod.item.UTF8String, mod.compatible);
    if (argc==2) return 0;
    if (getenv("CHANGE_LOAD"))
        [@"{}" writeToFile:[profile stringByAppendingPathComponent:@"dlc_load.json"]
                atomically:YES encoding:NSUTF8StringEncoding error:NULL];
    NSMutableSet *enabled = [NSMutableSet set];
    for (int i=3;i<argc;++i)
        [enabled addObject:[NSString stringWithFormat:@"mod/macpad_ugc_%s.mod", argv[i]]];
    if (getenv("REMOVE_DLC")) unlink(getenv("REMOVE_DLC"));
    NSMutableDictionary *edits = [NSMutableDictionary dictionary];
    if (getenv("DENY_DLC")) edits[@(getenv("DENY_DLC"))] = @NO;
    if (getenv("ALLOW_DLC")) edits[@(getenv("ALLOW_DLC"))] = @YES;
    return [p saveLanguage:@(argv[2]) enabled:enabled dlcChanges:edits] ? 3 : 0;
}}
"""


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class TestGameOptions(Folder):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.cli = Path(tmp.name) / "settings"
        subprocess.run(["clang", "-x", "objective-c", "-", "-I", CTL, "-framework", "Foundation",
                        "-fobjc-arc", "-Wall", "-Werror", "-Wno-deprecated-declarations", "-o", cls.cli],
                       input=DRIVER, text=True, check=True, timeout=45)

    def setUp(self):
        super().setUp()
        apps = self.root / "Steam Apps"
        game = apps / "common/Hearts of Iron IV"
        self.game = game
        game.mkdir(parents=True)
        (game / "launcher-settings.json").write_text(json.dumps({
            "gameId": "hoi4", "distPlatform": "steam", "rawVersion": "1.12.14",
            "exePath": "hoi4.app/Contents/MacOS/hoi4",
            "gameDataPath": "~/Documents/Paradox Interactive/Hearts of Iron IV"}))
        (game / "settings-layout.json").write_text(json.dumps([{
            "category": "System", "settings": [{"name": "language", "provider": "lang",
            "options": [{"label": "中文", "value": "l_simp_chinese"},
                        {"label": "English", "value": "l_english"}]}]}]))
        self.profile = self.root / "Documents/Paradox/HOI IV"
        self.profile.mkdir(parents=True)
        self.pdx = self.profile / "pdx_settings.txt"
        self.load = self.profile / "dlc_load.json"
        self.mod = self.profile / "mod/macpad_ugc_101.mod"
        self.workshop = apps / "workshop"
        self.acf = self.workshop / "appworkshop_394360.acf"
        self.content = self.workshop / "content/394360"
        for item, version in [("101", "1.12.*"), ("102", "1.20.*"), ("103", "1.12.14")]:
            path = self.content / item
            path.mkdir(parents=True)
            (path / "descriptor.mod").write_text(
                'tags={ "Historical" "Graphics" }\nname="试验"\nreplace_path="gfx/fonts"\n'
                f'supported_version="{version}"\nremote_file_id="{item}"\n')
        self.descriptor = self.content / "101/descriptor.mod"
        self.acf.write_text('"AppWorkshop" { "appid" "394360" "WorkshopItemsInstalled" {'
                            '"101" { "size" "123" } "102" {} } "WorkshopItemDetails" { "103" {} }}')

    def run_cli(self, *args, code=0, conflict=False, **overrides):
        env = dict(os.environ)
        env.update(overrides)
        if conflict:
            env["CHANGE_LOAD"] = "1"
        result = subprocess.run([self.cli, self.root, *args], capture_output=True,
                                text=True, env=env, timeout=6)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stdout

    def make_dlc(self, key="043", archive=False):
        folder = f"dlc/dlc{key}_pack/"
        file = f"{folder}dlc{key}.dlc"
        path = self.game / file
        path.parent.mkdir(parents=True)
        source = f'archive = "{folder}dlc{key}.zip"' if archive else f"path = {folder}"
        path.write_text(f'name = "Pack {key}"\r\n{source}\r\nsteam_id = "123"\r\n')
        return file

    def test_dlc_edits_keep_foreign_entries_and_order(self):
        first, second = self.make_dlc(), self.make_dlc("003", archive=True)
        original = {"disabled_dlcs": ["unmanaged", second, "dlc/other"], "other": 26,
                    "enabled_mods": ["mod/mine.mod"]}
        self.load.write_text(json.dumps(original))
        self.run_cli("l_english")
        self.assertEqual(self.load.read_text(), json.dumps(original))
        self.run_cli("l_simp_chinese", "101", DENY_DLC=first, ALLOW_DLC=second)
        self.assertEqual(json.loads(self.load.read_text()), {
            "disabled_dlcs": ["unmanaged", "dlc/other", first], "other": 26,
            "enabled_mods": ["mod/mine.mod", "mod/macpad_ugc_101.mod"]})
        self.run_cli("l_english", ALLOW_DLC=first)
        self.assertEqual(json.loads(self.load.read_text())["disabled_dlcs"], ["unmanaged", "dlc/other"])

    def test_dlc_missing_link_or_stale_install_never_writes(self):
        file = self.make_dlc()
        path = self.game / file
        data = path.read_bytes()
        self.run_cli("l_english", code=3, DENY_DLC="../unsafe")
        self.run_cli("l_english", code=3, DENY_DLC=file, REMOVE_DLC=path)
        other = self.root / "other.dlc"
        other.write_bytes(data)
        path.symlink_to(other)
        self.run_cli("l_english", code=3, DENY_DLC=file)
        path.unlink()
        for invalid in (data.replace(b"dlc/", b"../"), data + b'name="ambiguous"', b"x" * 16385):
            path.write_bytes(invalid)
            self.run_cli("l_english", code=3, DENY_DLC=file)
        self.assertFalse(self.pdx.exists())
        self.assertFalse(self.load.exists())
        self.assertEqual(other.read_bytes(), data)

    def test_legacy_quoted_directory_and_foreign_directory(self):
        file = self.make_dlc("032")
        path = self.game / file
        header = 'name="Legacy"\r\nsteam_id="123"\r\n'
        path.write_text(header + 'path = "dlc/dlc032_pack"\r\n')
        self.run_cli("l_english", DENY_DLC=file)
        self.assertEqual(json.loads(self.load.read_text())["disabled_dlcs"], [file])
        saved = self.load.read_bytes()
        for target in ("dlc/dlc032_other", "dlc/dlc032_pack/.", "dlc/dlc032_pack//"):
            path.write_text(header + f'path = "{target}"\r\n')
            self.run_cli("l_english", code=3, ALLOW_DLC=file)
            self.assertEqual(self.load.read_bytes(), saved)

    def test_inspection_is_read_only_and_installed_only(self):
        self.assertEqual(self.run_cli(), "1.12.14 l_english 2 2 0\n101 1\n102 0\n")
        self.assertEqual(list(self.profile.iterdir()), [])

    def test_language_and_workshop_round_trip(self):
        original = {"disabled_dlcs": ["dlc/a"], "enabled_mods": ["mod/local.mod"], "other": 9}
        self.load.write_text(json.dumps(original))
        descriptor = self.descriptor.read_bytes()
        self.run_cli("l_simp_chinese", "101")
        self.assertIn("l_simp_chinese", self.run_cli())
        self.assertEqual(self.pdx.read_bytes(),
                         b'"System"={\r\n\t"language"={\r\n\t\tvalue="l_simp_chinese"\r\n\t\tversion=0\r\n\t}\r\n}\r\n')
        self.assertEqual(json.loads(self.load.read_text())["enabled_mods"],
                         ["mod/local.mod", "mod/macpad_ugc_101.mod"])
        self.assertIn('replace_path="gfx/fonts"', self.mod.read_text())
        self.assertIn(f'path="{self.descriptor.parent}"', self.mod.read_text())
        self.assertEqual(self.descriptor.read_bytes(), descriptor)
        self.run_cli("l_english")
        self.assertEqual(json.loads(self.load.read_text()), original)
        self.assertIn("l_english", self.run_cli())

    def test_preserves_unrelated_records_comments_and_line_endings(self):
        original = (b'# "language"={}\r\n"Video"={value="auto"}\r\n'
                    b'System={ language={ value="l_english" version=7 } nested={value=off} }')
        self.pdx.write_bytes(original)
        self.run_cli("l_simp_chinese")
        self.assertEqual(self.pdx.read_bytes(), original.replace(b"l_english", b"l_simp_chinese"))
        self.pdx.write_text('System={language={version=1}}')
        self.run_cli("l_simp_chinese")
        self.assertEqual(self.pdx.read_text().count("version="), 1)

    def test_conflict_rolls_back_new_files_and_changes(self):
        self.pdx.write_bytes(b"System={}")
        self.run_cli("l_simp_chinese", "101", code=3, conflict=True)
        self.assertEqual(self.load.read_bytes(), b"{}")
        self.assertEqual(self.pdx.read_bytes(), b"System={}")
        self.assertFalse(self.mod.exists())

    def test_malformed_and_ambiguous_profiles(self):
        for raw in [b"System={", b"System={} system={}", b"System={language=3}", b"\xff",
                    b"System={language={value=en value=other}}", b"System={}\0"]:
            self.pdx.write_bytes(raw)
            self.run_cli("l_simp_chinese", code=2)
            self.assertEqual(self.pdx.read_bytes(), raw)
        self.pdx.unlink()
        for raw in ['{"enabled_mods":[1]}', "[]", "broken"]:
            self.load.write_text(raw)
            self.run_cli("l_simp_chinese", code=2)
            self.assertEqual(self.load.read_text(), raw)
        self.load.unlink()
        self.run_cli("l_not_installed", code=3)
        self.assertFalse(self.pdx.exists())

    def test_wrong_game_and_untrusted_descriptors(self):
        good = self.descriptor.read_text()
        for extra in ['path="/tmp"', 'Archive="x"', 'remote_file_id="2"',
                      'replace_path="../x"', 'name="duplicate"', 'tags={']:
            self.descriptor.write_text(good + extra)
            self.assertIn("2 1 1\n102 0", self.run_cli())
        self.descriptor.unlink()
        self.descriptor.symlink_to(self.content / "103/descriptor.mod")
        self.run_cli("l_english", "101", code=3)
        self.acf.write_text(self.acf.read_text().replace("394360", "730"))
        self.assertIn("2 -1 0", self.run_cli())
        self.assertFalse(self.mod.exists())

    def test_protect_foreign_files_and_links(self):
        self.mod.parent.mkdir()
        self.mod.write_text("my own descriptor")
        self.run_cli("l_simp_chinese", "101", code=3)
        self.assertEqual(self.mod.read_text(), "my own descriptor")
        self.mod.unlink()
        self.mod.parent.rmdir()
        self.mod.parent.symlink_to(self.root)
        self.run_cli("l_simp_chinese", "101", code=3)
        self.assertFalse((self.root / self.mod.name).exists())
        self.pdx.symlink_to(self.descriptor)
        self.run_cli("l_english", code=2)
        self.assertTrue(self.pdx.is_symlink())


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "AppKit required")
class TestLaunchSelection(Folder):
    def test_version_confirmation_belongs_to_one_selection(self):
        # Send real panel actions to stand-in controls without opening a window.
        driver = r"""
#import "MacWSHOI4Launcher.m"
@interface Control : NSObject
@property(getter=isEnabled) BOOL enabled;
@property(getter=isHidden) BOOL hidden;
@property NSInteger tag, state;
@property(copy) NSString *stringValue;
@end
@implementation Control
@end
int main(void) { @autoreleasepool {
    HOIPanel *panel = [HOIPanel new];
    panel.confirm = (id)[Control new];
    panel.play = (id)[Control new];
    panel.hint = (id)[Control new];
    HOIMod *other = [HOIMod new], *supported = [HOIMod new];
    other.file = @"other.mod";
    supported.file = @"supported.mod";
    supported.compatible = YES;
    panel.game = [HOIProfile new];
    panel.game.mods = @[other, supported];
    NSButton *first = (id)[Control new], *second = (id)[Control new];
    second.tag = 1;
    panel.checks = [@[first, second] mutableCopy];
    [panel selectionChanged:nil];
    if (!panel.play.enabled || !panel.confirm.hidden || panel.hint.hidden) return 1;
    first.state = NSControlStateValueOn;
    [panel selectionChanged:first];
    if (panel.play.enabled || panel.confirm.hidden || !panel.hint.hidden) return 2;
    panel.confirm.state = NSControlStateValueOn;
    [panel selectionChanged:panel.confirm];
    if (!panel.play.enabled) return 3;
    second.state = NSControlStateValueOn;
    [panel selectionChanged:second];
    if (panel.play.enabled || panel.confirm.state) return 4;
    panel.confirm.state = NSControlStateValueOn;
    [panel selectionChanged:panel.confirm];
    [panel selectionChanged:nil];  // A fresh Workshop snapshot needs a fresh choice.
    if (panel.play.enabled || panel.confirm.state) return 5;
    first.state = NSControlStateValueOff;
    [panel selectionChanged:first];
    panel.game.dlcs = @[@{@"file": @"packA"}, @{@"file": @"packB"}];
    panel.game.load = @{@"disabled_dlcs": @[@"packA"]};
    panel.dlcChecks = panel.checks;
    if (panel.dlcChanges.count) return 6;
    second.state = NSControlStateValueOff;
    if (![panel.dlcChanges isEqual:@{@"packB": @NO}]) return 7;
    first.state = NSControlStateValueOn;
    if (![panel.dlcChanges isEqual:@{@"packA": @YES, @"packB": @NO}]) return 8;
    return !panel.play.enabled || !panel.confirm.hidden || panel.hint.hidden;
}}
"""
        exe = self.root / "panel"
        subprocess.run(["clang", "-x", "objective-c", "-", "-I", CTL, "-framework", "AppKit",
                        "-fobjc-arc", "-Wall", "-Werror", "-Wno-deprecated-declarations", "-o", exe],
                       input=driver, text=True, check=True, timeout=45)
        subprocess.run([exe], check=True, timeout=10)


class TestSteamEntry(Folder):
    def setUp(self):
        super().setUp()
        wrapper = (BIN / "macws_intel_run.sh").read_text()
        # Substitute only the filesystem roots and the test runner's uid.
        self.game = self.root / "Steam Apps/Hearts of Iron IV"
        self.target = self.game / "hoi4.app/Contents/MacOS/hoi4"
        self.target.parent.mkdir(parents=True)
        self.cli = self.root / "ctl"
        self.translator = self.root / "TranslatedGame.app/Contents/MacOS/ocerz"
        self.translator.parent.mkdir(parents=True)
        self.first = self.game / "dowser"
        for path in (self.first, self.target, self.cli, self.translator):
            path.write_text("#!/bin/bash\nexit 99\n")
            path.chmod(0o755)
        self.cli.write_text('#!/bin/bash\n[ "$1" = hoi4-launcher ] || exit 73\nexit "$CHOICE"\n')
        self.translator.write_text('#!/bin/bash\nprintf "%s\\n" "$PWD" "$CFProcessPath" "$@"\n')
        self.entry = self.root / "run.sh"
        wrapper = wrapper.replace("/usr/local/share/macws/intel", str(self.root))
        wrapper = wrapper.replace("/Users/root/Library/Application Support/Steam/steamapps/common/"
                                  "Hearts of Iron IV", str(self.game))
        wrapper = wrapper.replace("/usr/local/bin/macwsworkspacectl", str(self.cli))
        self.entry.write_text(wrapper.replace('!= 501', f'!= {os.getuid()}'))

    def run_entry(self, target, *args, choice="0", mode="native", rc=0):
        result = subprocess.run(["/bin/bash", "-p", self.entry, mode, target, *args], cwd=self.root,
                                env={"CHOICE": choice, "PATH": "/usr/bin:/bin"},
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, rc, result.stderr)
        return result.stdout.splitlines()

    def test_play_preserves_literal_arguments_and_skip(self):
        args = ["--", "-language=l_english", "a b", "$(touch unexpected)", "last"]
        prefix = [str(self.game), str(self.target), "-native", str(self.target)]
        self.assertEqual(self.run_entry(self.first, *args), prefix + ["-gdpr-compliant", *args[2:]])
        self.assertEqual(self.run_entry(self.first), prefix + ["-gdpr-compliant"])
        self.assertEqual(self.run_entry(self.target, *args, choice="2", mode="gl"), prefix + args)
        self.assertFalse((self.game / "unexpected").exists())

    def test_cancel_and_failed_launch_do_not_fall_through(self):
        self.assertFalse(self.run_entry(self.first, choice="2"))
        self.assertFalse(self.run_entry(self.first, choice="66", rc=66))
        self.assertFalse(self.run_entry(self.first, mode="other", rc=64))
        self.target.chmod(0o644)
        self.assertFalse(self.run_entry(self.first, rc=66))

    def test_refresh_only_the_original_optional_guest_wrapper(self):
        src = BIN / "macws_intel_run.sh"
        module = runpy.run_path(str(BIN / "macws_refresh_intel_entry.py"))
        refresh = module["refresh"]
        entry = self.root / "usr/local/share/macws/intel/run.sh"
        refresh(self.root, src)
        self.assertFalse(entry.exists())
        entry.parent.mkdir(parents=True)
        entry.write_text("original")
        with mock.patch.dict(refresh.__globals__, {"trusted": lambda path, kind: True}):
            refresh(self.root, src)
            self.assertEqual(entry.read_text(), "original")
            import hashlib
            with mock.patch.dict(refresh.__globals__, {"PREVIOUS": hashlib.sha256(b"original").hexdigest()}):
                before = entry.stat().st_ino
                refresh(self.root, src)
                self.assertEqual(entry.read_bytes(), src.read_bytes())
                self.assertNotEqual(entry.stat().st_ino, before)
                self.assertEqual(entry.stat().st_mode & 0o777, 0o644)
