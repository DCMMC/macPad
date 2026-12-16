"""Run the on-demand checks against disposable commands, never a live workspace."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("macws_session_check.sh")


class SessionChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.trace = self.root / "trace"
        self.script = self.root / "session"
        text = SCRIPT.read_text().replace("/var/jb/usr/bin:", f"{self.root}:")
        text = text.replace("bin=/var/jb/usr/macOS/bin", f"bin='{self.root}'")
        text = text.replace("root=/var/mnt/rootfs", f"root='{self.root}'")
        self.script.write_text(text)
        self.command("id", 'echo "${TEST_UID:-0}"')
        self.command("timeout", r"""
case "$1:$2:$3" in
    -k:1:3) ;;
    -k:2:15) test "$4" = "${0%/*}/launchdchrootexec" ;;
    *) exit 25 ;;
esac
shift 3
exec "$@"
""")
        self.command("macwsthermal", 'echo "thermal-state=${STATE:-nominal} raw=0"')
        self.command("macws_control_probe", """
echo 'ok=yes launched-pid=0'
echo "protocol=12 rootfs=yes windowserver=yes busy=${BUSY:-no} startup-retry=no phase=ready"
""")
        self.command("launchdchrootexec", r"""
test "$1:$2" = 501:501 || exit 21
test "$3" = "${0%/*}" && test "$4" = /usr/local/bin/macwsworkspacectl || exit 22
test -z "${PRIVATE_VALUE-}" && test "$HOME" = /Users/mobile || exit 23
test "$PATH" = /usr/bin:/bin:/usr/sbin:/sbin || exit 24
if [ "$5" = verify-image-filter ]; then
    test "$#" = 6 && test "$6" = 16 || exit 26
    echo "$5 $6" >> "$3/trace"
    if [ -f "$3/image-exit" ]; then exit "$(cat "$3/image-exit")"; fi
else
    test "$#" = 5 || exit 27
    echo "$5" >> "$3/trace"
fi
if [ -f "$3/heat" ]; then echo 'echo thermal-state=serious' > "$3/macwsthermal"; fi
if [ -f "$3/fail" ] && [ "$5" = verify-web-content ]; then exit 1; fi
""")

    def command(self, name, body):
        file = self.root / name
        file.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        file.chmod(0o700)

    def check(self, expected, *args, **env):
        result = subprocess.run(["/bin/sh", self.script, *args], timeout=5, capture_output=True,
                                text=True, env=dict(os.environ, PRIVATE_VALUE="private", **env))
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_default_is_offline_and_network_is_independent(self):
        local = ["verify-user-session", "inspect-address-space", "verify-script-engine",
                 "verify-html-import", "verify-web-content"]
        self.check(0)
        self.assertEqual(self.trace.read_text().splitlines(), [*local, "verify-image-filter 16"])
        self.trace.unlink()
        (self.root / "fail").touch()
        self.check(1, "--network")
        self.assertEqual(self.trace.read_text().splitlines(),
                         [*local, "verify-network", "verify-web-network", "verify-image-filter 16"])

    def test_image_probe_failure_timeout_and_signal(self):
        for status in (4, 64, 124, 134):
            with self.subTest(status=status):
                (self.root / "image-exit").write_text(str(status))
                self.assertIn(f"probe=verify-image-filter result={status}\n", self.check(1))

    def test_usage_sleep_busy_and_heat_stop_before_the_next_probe(self):
        self.check(64, "verify-web-network")
        self.check(64, "--network", "extra")
        self.check(77, TEST_UID="501")
        self.check(75, STATE="serious")
        self.check(75, BUSY="yes")
        marker = self.root / "private/tmp/macws_workspace_sleeping"
        marker.parent.mkdir(parents=True)
        marker.touch()
        self.check(75)
        self.assertFalse(self.trace.exists())
        marker.unlink()
        (self.root / "heat").touch()
        self.check(75)
        self.assertEqual(self.trace.read_text().splitlines(), ["verify-user-session"])
