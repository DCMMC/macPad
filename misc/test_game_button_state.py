"""Execute the shared state/wire invariants; inspect only boundary wiring."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class GameButtonStateTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "requires C compiler")
    def test_holds_sources_release_and_rolling_wire(self):
        source = r'''
#include <assert.h>
#include <math.h>
#include "macws_game_buttons.h"
int main(void) {
    MacWSGamePointerContacts contacts = {0};
    unsigned presses=0,releases=0;
    for (unsigned i=0;i<120;i++) {
        uint64_t id=100+i;
        assert(MacWSGamePointerBegin(&contacts,id,1)==1);presses++;
        // A terminal UIKit event can still name Primary in buttonMask;
        // its ended contact is authoritative, not that event snapshot.
        assert(MacWSGamePointerEnd(&contacts,id)==0);releases++;
    }
    assert(presses==120 && releases==120);
    assert(MacWSGamePointerBegin(&contacts,1,1)==1);
    assert(MacWSGamePointerBegin(&contacts,2,3)==3);
    assert(MacWSGamePointerEnd(&contacts,1)==2);
    assert(MacWSGamePointerEnd(&contacts,999)==2);
    assert(MacWSGamePointerEnd(&contacts,2)==0);
    assert(MacWSGamePointerBegin(&contacts,3,0)==1);
    assert(MacWSGamePointerEnd(&contacts,3)==0);
    assert(MacWSGamePointerBegin(&contacts,4,3)==1);
    assert(MacWSGamePointerEnd(&contacts,4)==0);
    MacWSGameButtonLedger ledger = {0};
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceIndirectPointer, 1) == 1);
    for (unsigned i = 0; i < 10000; i++) assert(MacWSGameButtons(&ledger) == 1);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceFinger, 1) == 1);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceIndirectPointer, 3) == 3);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceIndirectPointer, 0) == 1);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceFinger, 0) == 0);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceIndirectPointer, 2) == 2);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceFinger, 1) == 3);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceFinger, 0) == 2);
    assert(MacWSGameButtonsUpdate(&ledger, MacWSInputSourceIndirectPointer, 0) == 0);
    MacWSInputRecord record = {.version=10,.kind=MacWSInputKindGameButtons,
        .targetPID=123,.sceneID=MacWSInputSceneForWindow(17,0),
        .source=MacWSInputSourceIndirectPointer,.frameWidth=640,.frameHeight=480,
        .x=320,.y=240,.buttons=1};
    assert(MacWSGameButtonRecordValid(&record));
    record.buttons=0; assert(MacWSGameButtonRecordValid(&record));
    record.buttons=4; assert(!MacWSGameButtonRecordValid(&record)); record.buttons=1;
    record.version=9; assert(!MacWSGameButtonRecordValid(&record)); record.version=10;
    record.targetPID=0; assert(!MacWSGameButtonRecordValid(&record)); record.targetPID=123;
    record.sceneID=0; assert(!MacWSGameButtonRecordValid(&record));
    record.sceneID=MacWSInputSceneForWindow(17,0);
    record.flags=MacWSInputFlagGlobalSystemSurface; assert(!MacWSGameButtonRecordValid(&record));
    record.flags=0;record.x=NAN; assert(!MacWSGameButtonRecordValid(&record));
    record.x=640; assert(!MacWSGameButtonRecordValid(&record));record.x=320;
    record.source=MacWSInputSourceHardwareKeyboard;assert(!MacWSGameButtonRecordValid(&record));
    assert(MacWSInputWireVersionForKind(MacWSInputKindGameButtons)==10);
    assert(MacWSInputWireVersionForKind(MacWSInputKindRelativePointer)==9);
    assert(MacWSInputWireVersionForKind(MacWSInputKindTouchDown)==5);
    for (unsigned version=5;version<=10;version++)
        assert(MacWSInputVersionSupportsKind(version,MacWSInputKindTouchDown));
    assert(MacWSInputVersionSupportsKind(9,MacWSInputKindRelativePointer));
    assert(!MacWSInputVersionSupportsKind(9,MacWSInputKindGameButtons));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            main = pathlib.Path(directory) / "main.c"
            binary = pathlib.Path(directory) / "state"
            main.write_text(source)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I" + str(ROOT / "include"), str(main), "-o", str(binary)],
                           check=True, capture_output=True)
            subprocess.run([str(binary)], check=True, capture_output=True)

    def test_game_edges_do_not_enter_desktop_tap_or_buffered_tracking(self):
        app = (ROOT / "libmachook/AppInputBridge.m").read_text()
        start = app.index("    if (record.kind == MacWSInputKindGameButtons) {")
        end = app.index("    // RE/runtime-confirmed", start)
        block = app[start:end]
        self.assertIn("MacWSSendMouseEventWithStateBridge", block)
        self.assertNotIn("MacWSSetDeferredRFBDownEvent", block)
        self.assertNotIn("dispatch_after", block)
        self.assertLess(end, app.index("if (usesBufferedTracking && record.kind == MacWSInputKindTouchDown)"))
        host = (ROOT / "MacWSHost/Rendering/MacWSMetalView.m").read_text()
        self.assertIn("leftButton.pressedChangedHandler", host)
        self.assertIn("rightButton.pressedChangedHandler", host)
        self.assertIn("[previousOwner detachGamePointerDevice]", host)
        self.assertIn("[self releaseAllGameButtons]", host)
        self.assertIn("BOOL gameHold", host)
        main = (ROOT / "MacWSHost/main.m").read_text()
        self.assertIn("record.kind != MacWSInputKindGameButtons", main)
        broker = (ROOT / "macwsinputd/main.c").read_text()
        self.assertIn("return MacWSGameButtonRecordValid(record)", broker)


if __name__ == "__main__":
    unittest.main()
