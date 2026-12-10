/* SDL 3.4.16 audio backend for the MacPad PCM output ring. */
#include "SDL_internal.h"
#include "SDL_sysaudio.h"
#include "macws_audio_bridge.h"

#include <fcntl.h>
#include <mach/mach_time.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

struct SDL_PrivateAudioData {
    MacWSAudioRingHeader *ring;
    Uint8 *buffer;
    Uint64 period_ns;
    Uint64 deadline_ns;
    Uint64 owner;
    Uint64 silence_ticks;
};

static bool OpenDevice(SDL_AudioDevice *device)
{
    struct SDL_PrivateAudioData *state = SDL_calloc(1, sizeof(*state));
    if (!state) {
        return false;
    }
    device->hidden = state;
    device->spec = (SDL_AudioSpec){ SDL_AUDIO_S16, MACWS_AUDIO_CHANNELS,
                                  MACWS_AUDIO_SAMPLE_RATE };
    device->sample_frames = SDL_GetDefaultSampleFramesFromFreq(device->spec.freq);
    SDL_UpdatedAudioDeviceFormat(device);
    state->buffer = SDL_malloc(device->buffer_size);
    if (!state->buffer) {
        return false;
    }
    const size_t size = MacWSAudioRingBytes(MACWS_AUDIO_RING_CAPACITY_FRAMES);
    int fd = open(MACWS_AUDIO_RING_CHROOT_PATH, O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) {
        return SDL_SetError("MacPad audio ring could not be opened");
    }
    struct stat info;
    void *mapping = MAP_FAILED;
    if (fstat(fd, &info) == 0 && S_ISREG(info.st_mode) && info.st_size == (off_t)size) {
        mapping = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    }
    close(fd);
    if (mapping == MAP_FAILED) {
        return SDL_SetError("MacPad audio ring could not be mapped");
    }
    state->ring = mapping;
    if (__atomic_load_n(&state->ring->magic, __ATOMIC_ACQUIRE) != MACWS_AUDIO_RING_MAGIC ||
        state->ring->version != MACWS_AUDIO_RING_VERSION ||
        state->ring->sampleRate != MACWS_AUDIO_SAMPLE_RATE ||
        state->ring->channels != MACWS_AUDIO_CHANNELS ||
        state->ring->capacityFrames != MACWS_AUDIO_RING_CAPACITY_FRAMES) {
        return SDL_SetError("MacPad audio ring uses an incompatible format");
    }
    mach_timebase_info_data_t timebase;
    if (mach_timebase_info(&timebase) != KERN_SUCCESS || !timebase.numer || !timebase.denom) {
        return SDL_SetError("MacPad audio could not read the timebase");
    }
    state->silence_ticks = MACWS_AUDIO_OWNER_SILENCE_NANOSECONDS * timebase.denom / timebase.numer;
    state->owner = ((Uint64)getpid() << 32) | 1;
    state->period_ns = SDL_NS_PER_SECOND * device->sample_frames / device->spec.freq;
    SDL_Log("MacPad audio output opened at %d Hz, %d channels, %d frames per buffer",
            device->spec.freq, device->spec.channels, device->sample_frames);
    return true;
}

static void CloseDevice(SDL_AudioDevice *device)
{
    struct SDL_PrivateAudioData *state = device->hidden;
    if (state) {
        if (state->ring) {
            munmap(state->ring, MacWSAudioRingBytes(MACWS_AUDIO_RING_CAPACITY_FRAMES));
        }
        SDL_free(state->buffer);
        SDL_free(state);
        device->hidden = NULL;
    }
}

static bool WaitDevice(SDL_AudioDevice *device)
{
    struct SDL_PrivateAudioData *state = device->hidden;
    const Uint64 now = SDL_GetTicksNS();
    // Keep the sleep separate from SDL's device lock. Drop missed periods
    // after a long stall or wake instead of publishing a burst of old audio.
    if (state->deadline_ns <= now) {
        state->deadline_ns = now + state->period_ns;
    }
    SDL_DelayNS(state->deadline_ns - now);
    state->deadline_ns += state->period_ns;
    return true;
}

static Uint8 *GetDeviceBuffer(SDL_AudioDevice *device, int *size)
{
    return device->hidden->buffer;
}

static bool PlayDevice(SDL_AudioDevice *device, const Uint8 *buffer, int size)
{
    struct SDL_PrivateAudioData *state = device->hidden;
    MacWSAudioRingHeader *ring = state->ring;
    const size_t bytes_per_frame = MACWS_AUDIO_CHANNELS * MACWS_AUDIO_BYTES_PER_SAMPLE;
    if (size <= 0 || (size_t)size % bytes_per_frame != 0 ||
        (size_t)size / bytes_per_frame > MACWS_AUDIO_RING_CAPACITY_FRAMES) {
        return SDL_SetError("MacPad audio received an invalid PCM buffer");
    }
    const Sint16 *samples = (const Sint16 *)buffer;
    bool audible = false;
    for (size_t i = 0; i < (size_t)size / sizeof(*samples); ++i) {
        if (samples[i] >= 8 || samples[i] <= -8) {
            audible = true;
            break;
        }
    }
    const Uint64 now = mach_continuous_time();
    Uint64 *owner_slot = &ring->reserved[MACWS_AUDIO_RESERVED_OWNER_TOKEN];
    Uint64 *audible_slot = &ring->reserved[MACWS_AUDIO_RESERVED_OWNER_LAST_AUDIBLE];
    Uint64 owner = __atomic_load_n(owner_slot, __ATOMIC_ACQUIRE);
    if (owner != state->owner) {
        const Uint64 last = __atomic_load_n(audible_slot, __ATOMIC_ACQUIRE);
        // The persisted ring may carry a timestamp from an earlier boot.
        if (!audible || (owner && last && now >= last && now - last <= state->silence_ticks) ||
            !__atomic_compare_exchange_n(owner_slot, &owner, state->owner, false,
                                         __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            return true;
        }
    }
    if (audible) {
        __atomic_store_n(audible_slot, now, __ATOMIC_RELEASE);
    }

    Uint64 *lock = &ring->reserved[MACWS_AUDIO_RESERVED_WRITER_LOCK];
    if (__atomic_exchange_n(lock, 1, __ATOMIC_ACQUIRE) != 0) {
        return true;
    }
    const Uint64 frame = __atomic_load_n(&ring->writeFrame, __ATOMIC_RELAXED);
    const size_t offset = (frame % MACWS_AUDIO_RING_CAPACITY_FRAMES) * bytes_per_frame;
    const size_t first = SDL_min((size_t)size,
        MACWS_AUDIO_RING_CAPACITY_FRAMES * bytes_per_frame - offset);
    Uint8 *pcm = (Uint8 *)(ring + 1);
    SDL_memcpy(pcm + offset, buffer, first);
    if (first < (size_t)size) {
        SDL_memcpy(pcm, buffer + first, (size_t)size - first);
    }
    if (audible) {
        __atomic_store_n(&ring->lastAudibleMachTime, now, __ATOMIC_RELEASE);
    }
    __atomic_add_fetch(&ring->callbackCount, 1, __ATOMIC_RELAXED);
    __atomic_store_n(&ring->writeFrame, frame + (size_t)size / bytes_per_frame, __ATOMIC_RELEASE);
    __atomic_store_n(lock, 0, __ATOMIC_RELEASE);
    return true;
}

static bool Init(SDL_AudioDriverImpl *impl)
{
    impl->OpenDevice = OpenDevice;
    impl->CloseDevice = CloseDevice;
    impl->WaitDevice = WaitDevice;
    impl->GetDeviceBuf = GetDeviceBuffer;
    impl->PlayDevice = PlayDevice;
    impl->OnlyHasDefaultPlaybackDevice = true;
    return true;
}

AudioBootStrap MACPADAUDIO_bootstrap = {
    "macpad", "MacPad PCM output", Init, true, false
};
