"""Native boundary tests. Use in-memory PCM fixtures with no playback device."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r"""
#include <assert.h>
#include <dispatch/dispatch.h>
#include "macws_intel_launch.h"
static const char *image = MACWS_INTEL_UMBRELLA;
static int uid = 501, createError, startError, disposeError, formatError;
static int framesRequested, pullError, sizeReturned=2048, pumps, joins, failThread;
static int16_t pcm[1024] = {INT16_MIN, INT16_MAX};
static AudioQueueBuffer buffer = {.mAudioDataBytesCapacity = sizeof(pcm), .mAudioData=pcm};
static AudioQueueRef queue = (AudioQueueRef)(uintptr_t)123;
static void (*duringPull)(void);
static dispatch_semaphore_t started, pending, joining, resumePull;
static _Atomic int inFlight, disposals;
static void waitFor(dispatch_semaphore_t event) {
    assert(!dispatch_semaphore_wait(event, dispatch_time(DISPATCH_TIME_NOW, 3*NSEC_PER_SEC)));
}
static int mockPath(int pid, void *p, uint32_t n) {
    assert(pid == getpid());
    return (int)strlcpy(p, image, n);
}
static void output(void *u, AudioQueueRef q, AudioQueueBufferRef b) {}
static OSStatus fixtureCreate(const AudioStreamBasicDescription *f, AudioQueueOutputCallback cb, void *u,
        CFRunLoopRef loop, CFStringRef mode, UInt32 flags, AudioQueueRef *out) {
    if (!createError) *out = queue;
    return createError;
}
static OSStatus allocate(AudioQueueRef q, UInt32 size, AudioQueueBufferRef *out) {
    assert(q == queue && size >= sizeof(pcm)); *out = &buffer; return 0;
}
static OSStatus configure(AudioQueueRef q, const AudioStreamBasicDescription *f, const AudioChannelLayout *l) {
    assert(q == queue && f->mSampleRate == 44100 && !l); return formatError;
}
static OSStatus fixtureStart(AudioQueueRef q, const AudioTimeStamp *t) { return startError; }
static OSStatus fixtureDispose(AudioQueueRef q, Boolean immediate) {
    assert(q == queue && !atomic_load(&inFlight));
    atomic_fetch_add(&disposals, 1);
    return disposeError;
}
static OSStatus stop(AudioQueueRef q, Boolean immediate) { return 0; }
static OSStatus pull(AudioQueueRef q, const AudioTimeStamp *t, AudioQueueBufferRef b, UInt32 n) {
    assert(q == queue && b == &buffer);
    if (duringPull) duringPull();
    framesRequested = n;
    b->mAudioDataByteSize = sizeReturned;
    return pullError;
}
static MacWSAudioRingHeader *ring;
static MacWSAudioRingHeader *map(void) {
    size_t bytes = MacWSAudioRingBytes(MACWS_AUDIO_RING_CAPACITY_FRAMES);
    ring = mmap(NULL,bytes,PROT_READ|PROT_WRITE,MAP_ANON|MAP_PRIVATE,-1,0);
    assert(ring && ring != MAP_FAILED);
    ring->capacityFrames = MACWS_AUDIO_RING_CAPACITY_FRAMES;
    return ring;
}
static int spawn(pthread_t *t, const pthread_attr_t *a, void *(*fn)(void *), void *ctx) {
    assert(fn == MacWSSoftwareAudioCadenceMain && ctx);
    if (duringPull) return pthread_create(t, a, fn, ctx);
    if (failThread) return 1;
    *t = (pthread_t)(uintptr_t)12345;
    ++pumps;
    return 0;
}
static int join(pthread_t t, void **r) {
    ++joins;
    if (!duringPull) return 0;
    dispatch_semaphore_signal(joining);
    return pthread_join(t, r);
}
#define AudioQueueNewOutput fixtureCreate
#define AudioQueueStart fixtureStart
#define AudioQueueStop stop
#define AudioQueueDispose fixtureDispose
#define AudioQueueAllocateBuffer allocate
#define AudioQueueSetOfflineRenderFormat configure
#define AudioQueueOfflineRender pull
#define getuid() uid
#define geteuid() uid
#define proc_pidpath mockPath
#define MacWSMapAudioRing map
#define pthread_create spawn
#define pthread_join join
#include "AudioQueueBridge.h"
#undef pthread_create
#undef pthread_join
static OSStatus activate(AudioStreamBasicDescription *f) {
    AudioQueueRef q = NULL;
    return MacWSQueueNewOutput(f,output,NULL,CFRunLoopGetCurrent(),NULL,0,&q);
}

// Keep a real cadence thread in an output callback during disposal. Neither
// the callback nor a second transition may release the queue from under it.
static void blockPull(void) {
    waitFor(started);
    assert(atomic_fetch_add(&inFlight, 1) == 0);
    assert(MacWSQueueDispose(queue, 1) == kAudioQueueErr_InvalidRunState);
    dispatch_semaphore_signal(pending);
    waitFor(resumePull);
    assert(atomic_fetch_sub(&inFlight, 1) == 1);
}
static void *disposeQueue(void *unused) {
    assert(MacWSQueueDispose(queue, 1) == disposeError);
    return NULL;
}
static void testConcurrentRetirement(AudioStreamBasicDescription *format) {
    started = dispatch_semaphore_create(0);
    pending = dispatch_semaphore_create(0);
    joining = dispatch_semaphore_create(0);
    resumePull = dispatch_semaphore_create(0);
    duringPull = blockPull;
    sizeReturned = 512 * 4;
    assert(!activate(format));
    MacWSPlaybackQueue *original = gPlaybackQueues;
    assert(original && !MacWSQueueStart(queue, NULL));
    for (int retry = 0; retry < 2; ++retry) {
        // A native failure must restart the producer on its original queue.
        disposeError = retry ? 0 : -33;
        int before = atomic_load(&disposals);
        dispatch_semaphore_signal(started);
        waitFor(pending);
        pthread_t owner;
        assert(!pthread_create(&owner, NULL, disposeQueue, NULL));
        waitFor(joining);
        assert(MacWSQueueStart(queue, NULL) == kAudioQueueErr_InvalidRunState);
        assert(MacWSQueueDispose(queue, 1) == kAudioQueueErr_InvalidRunState);
        assert(atomic_load(&disposals) == before && atomic_load(&inFlight) == 1);
        dispatch_semaphore_signal(resumePull);
        assert(!pthread_join(owner, NULL));
        assert(atomic_load(&disposals) == before + 1 && !atomic_load(&inFlight));
        if (!retry) assert(gPlaybackQueues == original && ring->callbackCount == 1);
        else assert(!gPlaybackQueues);
    }
    duringPull = NULL;
    dispatch_release(started);
    dispatch_release(pending);
    dispatch_release(joining);
    dispatch_release(resumePull);
}
int main(void) {
    setenv("CFProcessPath","/not/game",1);
    assert(MacWSResolveAudioQueueSymbol("AudioQueueStart",fixtureStart)==fixtureStart);
    setenv("CFProcessPath",MACWS_HOI4_EXECUTABLE,1);
    assert(MacWSResolveAudioQueueSymbol("AudioQueueStart",fixtureStart)==MacWSQueueStart);
    assert(MacWSResolveAudioQueueSymbol("AudioQueueStart",fixtureDispose)==fixtureDispose);
    assert(MacWSResolveAudioQueueSymbol("AudioQueueNewInput",fixtureCreate)==fixtureCreate);
    uid=0;
    assert(MacWSResolveAudioQueueSymbol("AudioQueueNewOutput",fixtureCreate)==fixtureCreate);
    uid=501; image="/usr/bin/native";
    assert(MacWSResolveAudioQueueSymbol("AudioQueueStart",fixtureStart)==fixtureStart);
    image=MACWS_INTEL_BIN;
    assert(MacWSResolveAudioQueueSymbol("AudioQueueDispose",fixtureDispose)==MacWSQueueDispose);

    AudioStreamBasicDescription f = {44100,kAudioFormatLinearPCM,
        kAudioFormatFlagIsSignedInteger|kAudioFormatFlagIsPacked,4,1,4,2,16,0};
    createError=-18;
    assert(activate(&f)==-18 && !gPlaybackQueues);
    createError=0; f.mBytesPerFrame=2;
    assert(!activate(&f) && !gPlaybackQueues);
    f.mBytesPerFrame=4;
    assert(!activate(&f) && gPlaybackQueues);
    formatError=-77; startError=-88;
    assert(MacWSQueueStart(queue,NULL)==-88 && !pumps);
    formatError=0; startError=0; failThread=1;
    assert(MacWSQueueStart(queue,NULL)==kAudioQueueErr_CannotStart && !pumps);
    failThread=0;
    assert(!MacWSQueueStart(queue,NULL) && pumps==1);
    assert(!MacWSQueueStart(queue,NULL) && pumps==1);
    MacWSPlaybackQueue *p=gPlaybackQueues;
    AudioTimeStamp stamp={0};
    pullError=-99;
    assert(p->audio.pullPCM(p,&stamp,512)==-99 && !ring->writeFrame);
    pullError=0;sizeReturned=2176;
    assert(MacWSQueueRender(p,&stamp,512)==kAudio_ParamError && !ring->writeFrame);
    sizeReturned=2048;
    for(int i=0; i<147; i++) assert(!MacWSQueueRender(p,&stamp,512));
    assert(framesRequested==512 && !p->phase && ring->callbackCount==147);
    assert(ring->writeFrame == 512*160 && ring->lastAudibleMachTime);
    int16_t *samples=(int16_t *)(ring+1);
    assert(samples[2]<0 && samples[3]>0);
    sizeReturned=147*4;
    assert(!MacWSQueueRender(p,&stamp,512) && p->shortReads==1);
    assert(ring->writeFrame == 513*160);
    disposeError=-33;
    assert(MacWSQueueDispose(queue,1)==-33 && gPlaybackQueues==p && joins==1 && pumps==2);
    disposeError=0;
    assert(!MacWSQueueDispose(queue,1) && !gPlaybackQueues && joins==2);
    testConcurrentRetirement(&f);
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "AudioToolbox required")
class TestHOI4AudioQueue(unittest.TestCase):
    def test_native_queue_status_lifetime_and_clock(self):
        with tempfile.TemporaryDirectory() as name:
            binary = Path(name) / "probe"
            source = (ROOT / "libmachook/AudioRenderBridge.m").read_text()
            program = source[:source.index("DYLD_INTERPOSE(")] + FIXTURE
            subprocess.run(["clang", "-x", "objective-c", "-", "-I", ROOT, "-I", ROOT / "include",
                            "-I", ROOT / "libmachook", "-include", "Foundation/Foundation.h",
                            "-framework", "Foundation", "-framework", "AudioToolbox",
                            "-framework", "CoreFoundation", "-Wall", "-Werror", "-O2", "-o", binary],
                           input=program, text=True, check=True, timeout=40)
            subprocess.run([binary], check=True, timeout=10)
