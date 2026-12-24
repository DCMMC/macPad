#!/usr/bin/env python3
"""Exercise the prepared driver's drawable/texture accessors with a retiring layer."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def accessors(source: Path) -> str:
    text = (source / "MoltenVK/MoltenVK/GPUObjects/MVKImage.mm").read_text()
    owner = "MVKPresentableSwapchainImage::"
    methods = []
    for key in ("getCAMetalDrawable", "getMTLTexture(", "releaseMetalDrawable(",
                "acquireAndSignalWhenAvailable(", "getPresentationSignaler("):
        if text.count(owner + key) != 1:
            raise ValueError("expected one swapchain image method for " + key)
        pos = text.index(owner + key)
        start = text.rindex("\n", 0, pos)
        end = text.index("\n}", pos) + 2
        methods.append(text[start:end].replace(owner, ""))
    return "\n".join(methods)


# The fixture models the lifetime of the public texture accessor. The driver
# must also work when the layer no longer owns its texture after presentation.
PROGRAM = r"""
#import <Foundation/Foundation.h>
#include <cstdio>
#include <mutex>
#include <thread>
#include <vector>
using std::lock_guard;
using std::mutex;

static int live, created, reads, late;
@protocol MTLTexture <NSObject>
@property(readonly) unsigned pixelFormat;
@end
@protocol CAMetalDrawable <NSObject>
@property(readonly) id<MTLTexture> texture;
@end
@interface Texture : NSObject <MTLTexture>
@property unsigned pixelFormat;
@end
@implementation Texture
- (instancetype)init { if ((self = [super init])) { ++live; ++created; } return self; }
- (void)dealloc { --live; [super dealloc]; }
@end
@interface Drawable : NSObject <CAMetalDrawable>
@property(retain) Texture *source;
@property BOOL retired;
@end
@implementation Drawable
- (id<MTLTexture>)texture {
    ++reads;
    if (_retired) ++late;
    return _source;
}
- (void)dealloc { [_source release]; [super dealloc]; }
@end
@interface Layer : NSObject
@property unsigned attempts, invalid, empty;
@property(assign) Drawable *last;
@property(readonly) id<CAMetalDrawable> nextDrawable;
@end
@implementation Layer
- (id<CAMetalDrawable>)nextDrawable {
    ++_attempts;
    if (_empty) { --_empty; return nil; }
    Drawable *d = [[[Drawable alloc] init] autorelease];
    d.source = [[[Texture alloc] init] autorelease];
    d.source.pixelFormat = _invalid ? 0 : 80;
    if (_invalid) --_invalid;
    _last = d;
    return d;
}
@end

enum { VK_ERROR_OUT_OF_DATE_KHR = -1, VK_ERROR_OUT_OF_POOL_MEMORY = -2 };
using VkResult = int;
enum { kMVKCommandUseAcquireNextImage };
@protocol MTLCommandBuffer
- (void)commit;
@end
struct Device {
    Device* getAnyQueue() { return this; }
    id<MTLCommandBuffer> getMTLCommandBuffer(int) { return nil; }
};
struct MVKSemaphore {
    uint64_t deferSignal() { return 1; }
    bool isUsingCommandEncoding() { return false; }
};
struct MVKFence { int signaled = 0; };
struct MVKSwapchainSignaler { MVKFence *fence; MVKSemaphore *semaphore; uint64_t semaphoreSignalToken; };
static void track(MVKSwapchainSignaler) {}
static void signal(MVKSemaphore *, uint64_t, id<MTLCommandBuffer>) {}
static void signal(MVKFence *f) { if (f) ++f->signaled; }
struct Chain {
    Layer *layer = [Layer new];
    uint64_t counter = 0;
    uint64_t getNextAcquisitionID() { return ++counter; }
    ~Chain() { [layer release]; }
    Layer *getCAMetalLayer() { return layer; }
    uint32_t getImageCount() { return 3; }
};
struct Image {
    Chain *_swapchain;
    id<CAMetalDrawable> _mtlDrawable = nil;
    id<MTLTexture> _mtlDrawableTexture = nil, _mtlTextureHeadless = nil;
    mutex _drawableLock;
    mutex _availabilityLock;
    Device *_device = nullptr;
    struct { uint64_t acquisitionID = 0; bool isAvailable = true; } _availability;
    MVKSwapchainSignaler _preSignaler = {};
    std::vector<MVKSwapchainSignaler> _availabilitySignalers;
    int result = 0;
    struct Stats { struct Queue { int retrieveCAMetalDrawable; } queue; };
    Stats getPerformanceStats() { return {}; }
    uint64_t getPerformanceTimestamp() { return 0; }
    void addPerformanceInterval(int, uint64_t) {}
    int reportError(int err, const char*, ...) { return err; }
    void setConfigurationResult(int err) { result = err; }
    int getConfigurationResult() const { return result; }
    explicit Image(Chain *chain) : _swapchain(chain) {}
    @ACCESSORS@
};

int main() {
    @autoreleasepool {
        Chain chain;
        Image image(&chain);
        Layer *layer = chain.layer;
        layer.invalid = 1;
        layer.empty = 1;
        id<MTLTexture> first = [image.getMTLTexture(0) retain];
        bool ok = first && !image.result && layer.attempts == 3 && live == 1;
        layer.last.retired = YES;
        layer.last.source = nil;
        for (unsigned i = 0; i < 16; ++i)
            ok &= image.getMTLTexture(0) == first;
        ok &= !late && reads == 2 && layer.attempts == 3;
        image.releaseMetalDrawable();
        id<MTLTexture> next = image.getMTLTexture(0);
        ok &= next && next != first && layer.attempts == 4;
        [first release];
        image.releaseMetalDrawable();
        image.releaseMetalDrawable();
        ok &= !live;
        printf("retired reads=%d late=%d attempts=%u live=%d %s\n",
               reads, late, layer.attempts, live, ok ? "PASS" : "FAIL");
        if (!ok) return 1;

        layer.invalid = 3;
        ok &= !image.getMTLTexture(0) && image.result == VK_ERROR_OUT_OF_DATE_KHR && !live;
        layer.empty = 3;
        ok &= !image.getMTLTexture(0) && image.result == VK_ERROR_OUT_OF_POOL_MEMORY && !live;
        image._mtlTextureHeadless = [Texture new];
        ok &= image.getMTLTexture(0) == image._mtlTextureHeadless && layer.attempts == 10;
        [image._mtlTextureHeadless release];
        image._mtlTextureHeadless = nil;
        image.result = 0;

        // Concurrent first use must publish a single complete pair.
        id<MTLTexture> results[8] = {};
        std::vector<std::thread> threads;
        for (unsigned i = 0; i < 8; ++i)
            threads.emplace_back([&, i] { @autoreleasepool { results[i] = image.getMTLTexture(0); } });
        for (auto& thread : threads) thread.join();
        for (auto tex : results) ok &= tex && tex == results[0];
        ok &= layer.attempts == 11 && !image.result;
        image.releaseMetalDrawable();
        ok &= !live;
        printf("retry/headless/concurrent created=%d live=%d %s\n", created, live, ok ? "PASS" : "FAIL");

        // The asynchronous queue has not executed the first present yet.
        // A queued acquire must leave the render target with that present.
        // Hold all three textures so pointer comparisons cannot alias a reuse.
        MVKFence fences[3] = {};
        const unsigned before = layer.attempts;
        ok &= !image.acquireAndSignalWhenAvailable(nullptr, &fences[0]);
        id<MTLTexture> rendered = [image.getMTLTexture(0) retain];
        ok &= !image.acquireAndSignalWhenAvailable(nullptr, &fences[1]);
        ok &= !image.acquireAndSignalWhenAvailable(nullptr, &fences[2]);
        ok &= fences[0].signaled == 1 && !fences[1].signaled && !fences[2].signaled;
        id<MTLTexture> frames[3] = {};
        bool identity = true, distinct = true;
        for (int i = 0; i < 3; ++i) {
            frames[i] = [image.getMTLTexture(0) retain];
            if (i == 0) identity = frames[i] == rendered;
            for (int j = 0; j < i; ++j) distinct &= frames[i] != frames[j];
            Drawable *picked = [layer.last retain];
            auto next = image.getPresentationSignaler();
            ok &= next.fence == &fences[(i + 1) % 3];
            ok &= image._availability.isAvailable == (i == 2);
            picked.retired = YES;
            picked.source = nil;
            [picked release];
        }
        ok &= identity && distinct && layer.attempts == before + 3;
        ok &= image.getMTLTexture(0) == frames[2];
        ok &= !image.acquireAndSignalWhenAvailable(nullptr, nullptr);
        ok &= image.getMTLTexture(0) != frames[2];
        image.getPresentationSignaler();
        image.releaseMetalDrawable();
        [rendered release];
        for (auto tex : frames) [tex release];
        ok &= !live && !late;
        printf("queued first=%d distinct=%d attempts=%u live=%d %s\n",
               identity, distinct, layer.attempts - before, live, ok ? "PASS" : "FAIL");
        return !ok;
    }
}
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "drawable"
        subprocess.run(["clang++", "-std=c++17", "-fno-objc-arc", "-Wall", "-Werror",
                        "-framework", "Foundation", "-x", "objective-c++", "-", "-o", str(exe)],
                       input=PROGRAM.replace("@ACCESSORS@", accessors(args.source)), text=True, check=True)
        return subprocess.run([str(exe)], timeout=20).returncode


if __name__ == "__main__":
    raise SystemExit(main())
