"""Only a top-level copy of the main executable can use the 4200 adapter."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class SublimePathTest(unittest.TestCase):
    def test_relocated_main_executable(self):
        repo = Path(__file__).resolve().parents[1]
        code = (repo / "libmachook/Compatibility/MacWSSublimeProcess.m").read_text()
        start = code.index("static bool MacWSSublimeMainPath(")
        end = code.index("\n}", start) + 2
        source = '#include <stdbool.h>\n#include "macws_user_app_path.h"\n' + code[start:end] + r"""
int main(int argc, char *argv[]) {
    if (MacWSSublimeMainPath(NULL) || argc < 2) return 2;
    return MacWSSublimeMainPath(argv[1]) ? 0 : 1;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "path-test"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-I", repo / "include", "-x", "c", "-",
                            "-o", str(fixture)], text=True, input=source, check=True)
            user = "/Users/mobile/Applications/"
            suffix = ".app/Contents/MacOS/sublime_text"
            for path, accepted in [
                ("/Applications/Sublime Text" + suffix, True),
                (user + "Sublime Trial" + suffix, True),
                (user + "编辑器" + suffix, True),
                (user + "编辑器.App/Contents/MacOS/sublime_text", True),
                (user + "Other.APP/Contents/MacOS/sublime_text", True),
                ("/Applications/Sublime Text.App/Contents/MacOS/sublime_text", False),
                (user + "Copy.App/contents/MacOS/sublime_text", False),
                (user + "Copy.App/Contents/MacOS/Sublime_Text", False),
                (user + "Copy.App/Contents/MacOS/plugin_host-3.8", False),
                ("/Applications/Other" + suffix, False),
                ("/Users/root/Applications/Sublime Text" + suffix, False),
                (user + ".staging" + suffix, False),
                (user + "../Other" + suffix, False),
                (user + "Outer.app/Inner" + suffix, False),
                (user + suffix, False),
                (user + "Copy" + suffix + ".bak", False),
                (user + "Copy.app/Contents/MacOS/plugin_host-3.8", False),
            ]:
                with self.subTest(path=path):
                    self.assertEqual(subprocess.run([fixture, path]).returncode,
                                     0 if accepted else 1)
