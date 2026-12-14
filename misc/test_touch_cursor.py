"""Probe the production cursor handoff without controlling the host mouse."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TouchCursor(unittest.TestCase):
    def test_only_direct_primary_taps_on_confirmed_system_targets_restore(self):
        code = r"""
#include "MacWSTouchCursor.h"
#include <assert.h>
int main(void) {
    const unsigned flags = MacWSInputFlagGlobalSystemSurface | MacWSInputFlagDirectTouchTap;
    MacWSInputRecord tap = {
        .kind=MacWSInputKindTap, .source=MacWSInputSourceFinger, .flags=flags,
        .sceneID=MacWSInputSceneForWindow(0, 0), .targetPID=40,
        .frameWidth=1600, .frameHeight=900, .pressure=1, .contactID=37,
        .timestamp=2, .x=600, .y=865,
    };
    MacWSInputRecord ret;
    assert(MacWSReturnCursorRecord(&tap,40,52,.25,.5,&ret));
    assert(ret.kind==MacWSInputKindHover && ret.targetPID==40 && ret.x==400 && ret.y==450);
    assert(ret.pressure==0 && ret.contactID==0 && !ret.buttons);
    assert(ret.flags==MacWSInputFlagGlobalSystemSurface && ret.sceneID==tap.sceneID);
    assert(ret.version==MacWSInputWireVersionForKind(ret.kind));
    assert(!MacWSReturnCursorRecord(&tap,52,49,.1,.1,&ret));
    assert(!MacWSReturnCursorRecord(&tap,40,40,.1,.1,&ret));
    assert(!MacWSReturnCursorRecord(&tap,40,0,.1,.1,&ret));
    assert(!MacWSReturnCursorRecord(&tap,40,52,NAN,.1,&ret));
    assert(!MacWSReturnCursorRecord(&tap,40,52,.1,1,&ret));
    assert(!MacWSReturnCursorRecord(&tap,40,52,-.1,.9,&ret));
    for (unsigned k=1;k<=MacWSInputKindPerformQuit;k++) {
        tap.kind=k;
        assert(MacWSTapBorrowsCursor(&tap)==(k==MacWSInputKindTap));
    }
    tap.kind=MacWSInputKindTap;
    tap.source=MacWSInputSourceIndirectPointer;
    assert(!MacWSTapBorrowsCursor(&tap));
    tap.source=MacWSInputSourceFinger;
    tap.flags=MacWSInputFlagGlobalSystemSurface;
    assert(!MacWSTapBorrowsCursor(&tap));
    tap.flags=flags|MacWSInputFlagDoubleClick;
    assert(!MacWSTapBorrowsCursor(&tap));
    tap.flags=flags;
    tap.sceneID=MacWSInputSceneForWindow(88,0);
    assert(!MacWSTapBorrowsCursor(&tap));
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "tap"
            subprocess.run(["cc", "-x", "c", "-", "-std=c11", "-Wall", "-Werror",
                            "-I", ROOT / "macwsinputd", "-I", ROOT / "include",
                            "-o", exe], input=code, text=True, check=True)
            subprocess.run([exe], check=True, timeout=5)
