#!/usr/bin/env python3
"""Replay the prepared driver's present completion body with instrumented C++ objects."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def extract(source: Path) -> str:
    text = (source / "MoltenVK/MoltenVK/GPUObjects/MVKImage.mm").read_text()
    entry = "VkResult MVKPresentableSwapchainImage::presentCAMetalDrawable("
    if text.count(entry) != 1:
        raise ValueError("expected one present implementation")
    method = text.split(entry)[1].split("\n}", 1)[0]
    if "getCAMetalDrawableLocked();" in method:
        # Keep the actual ownership operations from the new acquisition
        # critical section. The separate drawable replay tests the pair.
        retain = method.index("\n\t\tretain();")
        held = method[retain:method.index("\n\t}", retain)]
        if held.count("[mtlDrwbl retain]") != 1 or method.index(
                "[mtlDrwbl retain]") > method.index("= getPresentationSignaler();"):
            raise ValueError("drawable must be held before the next acquisition")
        start = method.index("\n\tauto* fence = presentInfo.fence;")
    else:
        held = ""
        start = method.index("\n\tretain();")
    handler = "[mtlCmdBuff addCompletedHandler: ^(id<MTLCommandBuffer> mcb) {"
    end = method.index("}];", method.index(handler, start))
    # Translate only the Objective-C messages and block syntax. Keep actual
    # retain, fence, lookup, lock, notification and release ordering intact.
    return ((held + method[start:end]).replace(handler, "return [=]() {")
            .replace("[mtlDrwbl retain]", "mtlDrwbl->retain()")
            .replace("[mtlDrwbl release]", "mtlDrwbl->release()") + "\n};")


PROGRAM = r"""
#include <cstdio>
#include <initializer_list>
#include <mutex>
using std::lock_guard;

// Record deterministic interleavings without dereferencing a destroyed object.
struct mutex {
    int depth = 0;
    int invalid = 0;
    void lock() { if (++depth != 1) ++invalid; }
    void unlock() { if (--depth != 0) ++invalid; }
};
struct Ref {
    int refs = 1;
    void retain() { ++refs; }
    void release() { --refs; }
};
struct Info { unsigned presentId; Ref* fence; };
struct Image : Ref {
    mutex _detachmentLock;
    bool detachOnSignal = false;
    int late = 0, unlocked = 0, releaseLocked = 0, badFence = 0;
    unsigned signals = 0, notifications = 0, notifiedId = 0;
    struct Link {
        Image& image;
        bool attached = true;
        void check() {
            image.late += image.refs <= 0;
            image.unlocked += !image._detachmentLock.depth;
        }
        explicit operator bool() { check(); return attached; }
        Image* operator->() { check(); return &image; }
    } _swapchain{*this};

    void notifyPresentComplete(Info info) {
        ++notifications;
        notifiedId = info.presentId;
        unlocked += !_detachmentLock.depth;
    }
    void release() {
        releaseLocked += _detachmentLock.depth != 0;
        Ref::release();
    }
    void detach() {
        {
            lock_guard<mutex> lock(_detachmentLock);
            _swapchain.attached = false;
        }
        release();  // Drop the swapchain's image reference.
    }
    void signal(Ref* fence) {
        if (!fence) return;
        ++signals;
        badFence += fence->refs != 1;
        if (detachOnSignal) detach();  // The waiter tears down before signal returns.
    }
    auto schedule(Info presentInfo, Ref* mtlDrwbl) {
        @HANDLER@
    }
};

int main() {
    struct Case { const char* name; unsigned id; bool fence, detached, waiter; };
    int failures = 0;
    for (const Case& c : {
        Case{"normal", 42, true, false, false},
        Case{"no-fence", 11, false, false, false},
        Case{"zero-id", 0, true, false, false},
        Case{"detached", 5, false, true, false},
        Case{"fence-waiter", 7, true, false, true},
        Case{"zero-id-waiter", 0, true, false, true}
    }) {
        Image image;
        Ref fence, drawable;
        image.detachOnSignal = c.waiter;
        auto complete = image.schedule({c.id, c.fence ? &fence : nullptr}, &drawable);
        bool pass = image.refs == 2 && drawable.refs == 2 && fence.refs == 1 + c.fence;
        fence.release();
        drawable.release();
        if (c.detached) image.detach();
        complete();
        bool attached = !c.detached && !c.waiter;
        pass &= image.refs == int(attached) && !fence.refs && !drawable.refs &&
            image.signals == c.fence && !image.badFence &&
            image.notifications == (attached && c.id) && image.notifiedId == (attached ? c.id : 0) &&
            !image.late && !image.unlocked && !image.releaseLocked &&
            !image._detachmentLock.invalid && !image._detachmentLock.depth;
        std::printf("%s late=%d unlocked=%d signals=%u notifications=%u %s\n",
            c.name, image.late, image.unlocked, image.signals, image.notifications, pass ? "PASS" : "FAIL");
        failures += !pass;
    }
    return failures ? 1 : 0;
}
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "present"
        subprocess.run(["c++", "-std=c++17", "-x", "c++", "-", "-o", str(exe)],
                       input=PROGRAM.replace("@HANDLER@", extract(args.source)), text=True, check=True)
        raise SystemExit(subprocess.run([str(exe)]).returncode)


if __name__ == "__main__":
    main()
