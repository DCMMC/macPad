// Included by AudioRenderBridge.m to share its real-time clock, producer
// arbitration and ring. The guest keeps its native AudioQueue and callbacks.
#pragma once
#include "macws_intel_launch.h"
extern int proc_pidpath(int, void *, uint32_t);

typedef struct MacWSPlaybackQueue {
    AudioQueueRef queue;
    AudioQueueBufferRef buffer;
    MacWSAudioRenderContext audio;
    bool transitioning;
    bool offline;
    UInt32 phase;
    int16_t previous[2];
    uint64_t pulls, shortReads, errors;
    struct MacWSPlaybackQueue *next;
} MacWSPlaybackQueue;

static pthread_mutex_t gPlaybackLock = PTHREAD_MUTEX_INITIALIZER;
static MacWSPlaybackQueue *gPlaybackQueues;

// In units of 1/160 input frames, each 48 kHz output step consumes 147.
// A block has 557 or 558 outputs. Rounding every block to 557 loses about
// 24 frames per second. Interpolate through the previous block's last frame.
static void MacWSQueuePublish(MacWSPlaybackQueue *p, const int16_t *pcm, UInt32 frames) {
    if (!pcm || !frames || frames > 512) return;
    UInt32 end = frames * 160;
    UInt32 count = 0;
    uint16_t peak = 0;
    for (; p->phase < end; p->phase += 147, ++count) {
        UInt32 index = p->phase / 160;
        int weight = (int)(p->phase % 160);
        for (int ch = 0; ch < 2; ++ch) {
            int before = index ? pcm[(index - 1) * 2 + ch] : p->previous[ch];
            int current = pcm[index * 2 + ch];
            int sample = (before * (160 - weight) + current * weight) / 160;
            p->audio.scratch[count * 2 + ch] = (int16_t)sample;
            if (abs(sample) > peak) peak = (uint16_t)abs(sample);
        }
    }
    p->phase -= end;
    memcpy(p->previous, pcm + (frames - 1) * 2, sizeof(p->previous));
    MacWSCommitAudio(&p->audio, count, peak);
}

static OSStatus MacWSQueueRender(void *cookie, const AudioTimeStamp *time, UInt32 frames) {
    MacWSPlaybackQueue *p = cookie;
    AudioQueueBufferRef b = p->buffer;
    if (!b || frames > 512 || b->mAudioDataBytesCapacity < frames * 4)
        return kAudio_ParamError;
    b->mAudioDataByteSize = 0;
    OSStatus status = AudioQueueOfflineRender(p->queue, time, b, frames);
    ++p->pulls;
    if (status || !b->mAudioData || (b->mAudioDataByteSize & 3) ||
        b->mAudioDataByteSize > frames * 4) {
        ++p->errors;
        return status ?: kAudio_ParamError;
    }
    UInt32 actual = b->mAudioDataByteSize / 4;
    if (actual != frames) ++p->shortReads;
    MacWSQueuePublish(p, b->mAudioData, actual);
    return noErr;
}

static OSStatus MacWSQueueNewOutput(const AudioStreamBasicDescription *format,
        AudioQueueOutputCallback callback, void *user, CFRunLoopRef loop,
        CFStringRef mode, UInt32 flags, AudioQueueRef *out) {
    OSStatus result = AudioQueueNewOutput(format, callback, user, loop, mode, flags, out);
    if (result || !out || !*out || !callback || !loop || flags || !format ||
        format->mFormatID != kAudioFormatLinearPCM || format->mChannelsPerFrame != 2 ||
        format->mFormatFlags != (kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked) ||
        format->mBitsPerChannel != 16 || format->mBytesPerFrame != 4 ||
        format->mBytesPerPacket != 4 || format->mFramesPerPacket != 1 ||
        format->mSampleRate != 44100) return result;
    MacWSPlaybackQueue *p = calloc(1, sizeof(*p));
    if (!p) return result;
    p->audio.ring = MacWSMapAudioRing();
    if (!p->audio.ring) {
        free(p);
        return result;
    }
    p->audio.producerToken = ((uint64_t)(uint32_t)getpid() << 32) |
        atomic_fetch_add_explicit(&gMacWSAudioProducerSerial, 1, memory_order_relaxed);
    p->queue = *out;
    p->audio.pullPCM = MacWSQueueRender;
    p->audio.originalContext = p;
    p->audio.format = *format;
    pthread_mutex_lock(&gPlaybackLock);
    p->next = gPlaybackQueues;
    gPlaybackQueues = p;
    pthread_mutex_unlock(&gPlaybackLock);
    return result;
}

// Serialize transitions per queue without holding a lock around AudioToolbox
// or a thread join. Native calls can reenter client code.
static bool MacWSQueueBegin(AudioQueueRef queue, MacWSPlaybackQueue **out) {
    pthread_mutex_lock(&gPlaybackLock);
    MacWSPlaybackQueue *p = gPlaybackQueues;
    while (p && p->queue != queue) p = p->next;
    bool available = !p || (!p->transitioning &&
        (!p->audio.softwareCadenceThreadCreated ||
         !pthread_equal(p->audio.softwareCadenceThread, pthread_self())));
    if (p && available) p->transitioning = true;
    pthread_mutex_unlock(&gPlaybackLock);
    *out = p;
    return available;
}

static void MacWSQueueEnd(MacWSPlaybackQueue *p, bool retire) {
    pthread_mutex_lock(&gPlaybackLock);
    if (retire) {
        MacWSPlaybackQueue **slot = &gPlaybackQueues;
        while (*slot && *slot != p) slot = &(*slot)->next;
        if (*slot) *slot = p->next;
    }
    p->transitioning = false;
    pthread_mutex_unlock(&gPlaybackLock);
    if (!retire) return;
    fprintf(stderr, "#### MACWS-AUDIO queue retired pid=%d pulls=%llu short=%llu errors=%llu\n",
            getpid(), p->pulls, p->shortReads, p->errors);
    munmap(p->audio.ring, (size_t)MacWSAudioRingBytes(MACWS_AUDIO_RING_CAPACITY_FRAMES));
    free(p);
}

static bool MacWSQueueDrive(MacWSPlaybackQueue *p) {
    if (p->audio.softwareCadenceThreadCreated) return true;
    atomic_store_explicit(&p->audio.softwareCadenceRunning, true, memory_order_release);
    if (pthread_create(&p->audio.softwareCadenceThread, NULL,
                       MacWSSoftwareAudioCadenceMain, &p->audio)) {
        atomic_store_explicit(&p->audio.softwareCadenceRunning, false, memory_order_release);
        return false;
    }
    p->audio.softwareCadenceThreadCreated = true;
    return true;
}

static OSStatus MacWSQueueStart(AudioQueueRef queue, const AudioTimeStamp *time) {
    MacWSPlaybackQueue *p = NULL;
    if (!MacWSQueueBegin(queue, &p)) return kAudioQueueErr_InvalidRunState;
    if (!p) return AudioQueueStart(queue, time);
    if (!p->offline && !time) {
        // Use the original sample rate. The Ventura converter returned 2176
        // bytes for a request of 2048 when asked to render directly at 48 kHz.
        // 512 frames evenly divides each of the two 1024-frame client buffers.
        OSStatus setup = p->buffer ? noErr : AudioQueueAllocateBuffer(queue, 4096 * 4, &p->buffer);
        if (!setup && p->buffer)
            setup = AudioQueueSetOfflineRenderFormat(queue, &p->audio.format, NULL);
        p->offline = !setup && p->buffer;
        if (setup) fprintf(stderr, "#### MACWS-AUDIO queue setup status=%d\n", (int)setup);
    }
    OSStatus status = AudioQueueStart(queue, time);
    if (!status && p->offline && !p->audio.softwareCadenceThreadCreated) {
        if (!MacWSQueueDrive(p)) {
            AudioQueueStop(queue, true);
            status = kAudioQueueErr_CannotStart;
        } else {
            fprintf(stderr, "#### MACWS-AUDIO queue started pid=%d source=44100 output=48000 frames=512\n", getpid());
        }
    }
    MacWSQueueEnd(p, false);
    return status;
}

static OSStatus MacWSQueueDispose(AudioQueueRef queue, Boolean immediate) {
    MacWSPlaybackQueue *p = NULL;
    if (!MacWSQueueBegin(queue, &p)) return kAudioQueueErr_InvalidRunState;
    if (!p) return AudioQueueDispose(queue, immediate);
    bool running = p->audio.softwareCadenceThreadCreated;
    if (running) {
        atomic_store_explicit(&p->audio.softwareCadenceRunning, false, memory_order_release);
        pthread_join(p->audio.softwareCadenceThread, NULL);
        p->audio.softwareCadenceThreadCreated = false;
    }
    // The native queue owns all allocated buffers. A failed disposal leaves
    // the original queue and its producer registration intact.
    OSStatus result = AudioQueueDispose(queue, immediate);
    if (result && running && !MacWSQueueDrive(p))
        fprintf(stderr, "#### MACWS-AUDIO queue resume after failed disposal failed\n");
    MacWSQueueEnd(p, !result);
    return result;
}

void *MacWSResolveAudioQueueSymbol(const char *symbol, void *original) {
    if (!symbol || !original || getuid() != 501 || geteuid() != 501) return original;
    bool create = !strcmp(symbol, "AudioQueueNewOutput") && original == (void *)AudioQueueNewOutput;
    bool start = !strcmp(symbol, "AudioQueueStart") && original == (void *)AudioQueueStart;
    bool dispose = !strcmp(symbol, "AudioQueueDispose") && original == (void *)AudioQueueDispose;
    if (!create && !dispose && !start) return original;
    const char *game = getenv("CFProcessPath");
    char path[PATH_MAX] = {0};
    if (!game || strcmp(game, MACWS_HOI4_EXECUTABLE) ||
        proc_pidpath(getpid(), path, sizeof(path)) <= 0 ||
        (strcmp(path, MACWS_INTEL_BIN) && strcmp(path, MACWS_INTEL_UMBRELLA)))
        return original;
    if (start) return (void *)MacWSQueueStart;
    return create ? (void *)MacWSQueueNewOutput : (void *)MacWSQueueDispose;
}
