"""Exercise in-place desktop repair without querying or changing real jobs."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "layout/usr/macOS/bin/macos_gui.sh").read_text()


def function(name):
    start = SCRIPT.index("\n" + name + "() {")
    return SCRIPT[start:SCRIPT.index("\n}", start) + 2] + "\n"


# Run the actual snapshot probe, list parsers and desktop transaction. Jobs
# exist only in this shell, all paths are in its private temporary directory.
DRIVER = r"""
set -u
PATH=/nonexistent
LOGDIR=.
ROOTFS=./rootfs
P_INPUTD=input
P_DISPLAYD=display
P_FINDER=finder
CHROOTEXEC=client
WORKSPACECTL_BIN=/usr/local/bin/macwsworkspacectl
THERMAL_STATE=nominal
thermal_snapshot() { [ "$mode" != thermal ]; }
ensure_desktop_metal_routes() { [ "$mode" != routes-failed ]; }
env() {
    printf 'graphics %s\n' "$*" >>events
    case "$mode:$*" in
        image-failed:*verify-image-filter*) return 2 ;;
        icon-timeout:*verify-file-icon) return 124 ;;
        icon-changed:*verify-file-icon) icon=36 ;;
    esac
    return 0
}
icon=35
mode=$1
disk=31
list=32
ws=30
case "$mode" in
    absent|load-failed|never-ready) list="" ;;
    dormant|activated|start-failed) list=- ;;
    both-dormant) disk=-; list=- ;;
    bad-with-missing-disk) disk="" ;;
    both) disk=""; list="" ;;
    alias) list=$disk ;;
    invalid) list=1 ;;
esac
log() { printf '%s\n' "$*"; }
awk() { /usr/bin/awk "$@"; }
grep() { /usr/bin/grep "$@"; }
sleep() { [ "$1" != 0.1 ] || /bin/sleep 0.005; }
rm() { :; }
tail() { :; }
kill() {
    if [ "$1" != -0 ]; then echo "forbidden signal $*" >>events; return 1; fi
    case "$2" in
        30|31|35) return 0 ;;
        32) [ "$mode" != dead ] ;;
        *) builtin kill -0 "$2" ;;
    esac
}
client() {
    echo "probe $*" >>events
    [ "$mode" != no-reply ] || return 0
    printf 'shared-file-list-ready items=0 seed=9\n'
    if [ "$mode" = bad-status ]; then return 2; fi
}
launchctl() {
    case "$1" in
        list)
            if [ "$#" = 2 ]; then
                case "$2" in
                    "$SHAREDFILELISTD_LABEL") pid=$list ;;
                    "$ICONSERVICESAGENT_LABEL") pid=$icon ;;
                    "$MACOS_DISKARBITRATIOND_LABEL") pid=$disk ;;
                    *) echo "forbidden list $*" >>events; return 1 ;;
                esac
                if [ "$mode" = activated ] ||
                    { [ "$mode" = changed ] && [ "$2" = "$SHAREDFILELISTD_LABEL" ]; }; then
                    pid=34
                fi
                [ "$mode" != never-ready ] || pid=-
                printf '"PID" = %s;\n' "$pid"
                return
            fi
            printf 'PID\tStatus\tLabel\n'
            if [ "$mode" != lost-server ]; then
                printf '%s\t0\t%s\n' "$ws" "$WINDOWSERVER_LABEL"
            fi
            printf '61\t0\t%s.other\n' "$SHAREDFILELISTD_LABEL"
            [ -z "$disk" ] || printf '%s\t0\t%s\n' "$disk" "$MACOS_DISKARBITRATIOND_LABEL"
            [ -z "$list" ] || printf '%s\t0\t%s\n' "$list" "$SHAREDFILELISTD_LABEL"
            case "$mode" in
                duplicate|bad-with-missing-disk) printf '19\t0\t%s\n' "$SHAREDFILELISTD_LABEL" ;;
                incomplete) printf '31\t0\n' ;;
                failed-query) return 1 ;;
            esac
            ;;
        load|start)
            echo "$*" >>events
            [ "$mode" != load-failed ] && [ "$mode" != start-failed ] || return 2
            case "$*" in
                "load $MACOS_DISKARBITRATIOND_PLIST"|"start $MACOS_DISKARBITRATIOND_LABEL") disk=31 ;;
                "load $SHAREDFILELISTD_PLIST"|"start $SHAREDFILELISTD_LABEL") list=32 ;;
                *) echo "forbidden $*" >>events; return 1 ;;
            esac
            ;;
        *) echo "forbidden $*" >>events; return 1 ;;
    esac
}
ws_pid() { echo "$ws"; }
proc_running() { return 0; }
write_plists() { :; }
ensure_desktop_job() { :; }
ensure_cfprefsd_dirhelper_tree() { :; }
verify_preferences_persistence() { :; }
verify_mobile_preferences_persistence() { :; }
verify_launchservices_database_for_desktop_repair() { :; }
publish_desktop_operation_services() { :; }
retire_desktop_job() { echo retirement >>events; }
retire_desktop_job_pair() { echo retirement >>events; }
ensure_iconservices_store_tree() { :; }
load_desktop_job() { echo loading >>events; }
desktop_job_loaded() { return 0; }
apply_workspace_wallpaper() { :; }
reload_desktop_job() { echo reload >>events; }
wait_for_desktop_input_route() { :; }
wait_for_fresh_final_composite() { [ "$mode" != no-composite ]; }
"""
REPAIR = function("repair_desktop")
NAMES = ("launchd_job_pid", "wait_for_desktop_job_pid", "probe_sharedfilelistd",
         "ensure_desktop_file_job", "repair_sharedfilelistd",
         "probe_desktop_graphics", "verify_desktop_file_icon")
SETUP = "".join(function(name) for name in NAMES)
VARIABLES = set(re.findall(r'\$([A-Z_]+_(?:PLIST|LABEL))', REPAIR + SETUP))
SETUP += "".join(f"{var}={var}\n" for var in sorted(VARIABLES))


class SharedFileListRepair(unittest.TestCase):
    def replay(self, mode, code):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("MACOS_DISKARBITRATIOND_PLIST", "SHAREDFILELISTD_PLIST", "events"):
                (root / name).touch()
            run = subprocess.run(["/bin/bash", "-c", DRIVER + SETUP + REPAIR + "repair_desktop\n",
                                  "repair", mode], cwd=root, capture_output=True, text=True, timeout=5)
            events = (root / "events").read_text().splitlines()
            self.assertEqual(run.returncode, code, run.stdout + run.stderr + repr(events))
            self.assertEqual(run.stderr, "")
            self.assertFalse(any(row.startswith("forbidden") for row in events), events)
            return events

    def test_reuses_live_services_and_starts_only_missing_or_dormant_jobs(self):
        for mode, operations in (
            ("healthy", []),
            ("absent", ["load SHAREDFILELISTD_PLIST"]),
            ("dormant", ["start SHAREDFILELISTD_LABEL"]),
            ("both", ["load MACOS_DISKARBITRATIOND_PLIST", "load SHAREDFILELISTD_PLIST"]),
            ("both-dormant", ["start MACOS_DISKARBITRATIOND_LABEL", "start SHAREDFILELISTD_LABEL"]),
        ):
            with self.subTest(mode=mode):
                events = self.replay(mode, 0)
                graphics = [row for row in events if row.startswith("graphics ")]
                self.assertEqual(len(graphics), 2)
                for event, suffix in zip(graphics, ("verify-image-filter 16", "verify-file-icon")):
                    self.assertIn("-i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME=/Users/mobile", event)
                    self.assertTrue(event.endswith("/var/jb/usr/bin/timeout -k 2 15 client "
                        "501 501 ./rootfs /usr/local/bin/macwsworkspacectl " + suffix), event)
                self.assertLess(events.index(graphics[0]), events.index("retirement"))
                self.assertLess(events.index("loading"), events.index(graphics[1]))
                self.assertLess(events.index(graphics[1]), events.index("reload"))
                self.assertEqual(events[:events.index(graphics[0])], operations + [
                    "probe 0 0 ./rootfs /usr/local/bin/macwsworkspacectl shared-file-list-ready"])

    def test_unconfirmed_state_prevents_agent_restarts_and_rebuild(self):
        for mode in ("lost-server", "failed-query", "incomplete", "duplicate", "invalid",
                     "activated", "bad-with-missing-disk", "start-failed",
                     "alias", "dead", "no-reply", "bad-status", "changed", "never-ready", "load-failed"):
            with self.subTest(mode=mode):
                events = self.replay(mode, 1)
                if mode in ("no-reply", "bad-status", "changed"):
                    self.assertEqual(len(events), 1)
                    self.assertTrue(events[0].startswith("probe "))
                elif mode in ("never-ready", "load-failed"):
                    self.assertEqual(events, ["load SHAREDFILELISTD_PLIST"])
                elif mode == "start-failed":
                    self.assertEqual(events, ["start SHAREDFILELISTD_LABEL"])
                else:
                    self.assertEqual(events, [])

    def test_unhealthy_graphics_never_request_a_session_rebuild(self):
        for mode in ("thermal", "routes-failed", "image-failed", "icon-timeout", "icon-changed"):
            with self.subTest(mode=mode):
                events = self.replay(mode, 1)
                if mode in ("thermal", "routes-failed"):
                    self.assertFalse(any(row.startswith("graphics ") for row in events))
                if not mode.startswith("icon-"):
                    self.assertNotIn("retirement", events)
                self.assertNotIn("reload", events)

    def test_only_later_composite_failure_requests_session_rebuild(self):
        self.assertIn("reload", self.replay("no-composite", 2))
