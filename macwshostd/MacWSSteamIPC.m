// Steam process coordination has its own queues. No Steam handshake can
// depend on hostd's GUI launch queue, which can be waiting on the client.
@import Foundation;
@import Darwin;

#import "MacWSSteamIPC.h"
#import "MacWSHostLog.h"
#include "../include/macws_steam_mach_rendezvous_protocol.h"
#include "../include/macws_steam_semaphore_protocol.h"

#include <dispatch/dispatch.h>
#include <fcntl.h>
#include <mach/mach_time.h>
#include <mach/task.h>
#include <pthread.h>
#include <pwd.h>
#include <sched.h>
#include <signal.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

static dispatch_queue_t gSteamSemaphoreQueue;
static dispatch_queue_t gSteamMachRendezvousQueue;
static dispatch_source_t gSteamSemaphoreWaitListener;
static int gSteamSemaphoreWaitListenerDescriptor = -1;

typedef struct {
    uint64_t generation;
    uint32_t references;
    uint32_t value;
    BOOL unlinked;
    // Retained for the complete POSIX generation, including after unlink.
    // Protocol v23 makes this vnode the counter authority shared with the
    // chroot clients; entry->value is only a synchronized log/reply mirror.
    int stateDescriptor;
    char name[112];
    mach_port_t waiterPorts[32];
    uint32_t waiterCount;
    int waiterSockets[32];
    uint64_t waiterSocketRequestIDs[32];
    uint64_t waiterSocketIDs[32];
    uint32_t waiterSocketCount;
    uint64_t pollingWaiters[64];
    uint8_t pollingWaiterGranted[64];
    uint32_t pollingWaiterCount;
} MacWSSteamSemaphoreEntry;

static NSMutableDictionary<NSString *, NSValue *> *gSteamSemaphoreNames;
static NSMutableDictionary<NSString *, NSNumber *> *gSteamMachRendezvousPorts;
static NSMutableDictionary<NSNumber *, NSValue *> *gSteamSemaphoreGenerations;
// name -> generation returned by the latest successful unlink. A protocol-v23
// recreate must present that exact receipt before it may retire a name won by
// a racing opener. This keeps ordinary O_CREAT|O_EXCL strict.
static NSMutableDictionary<NSString *, NSNumber *> *
    gSteamSemaphoreUnlinkReceipts;
static uint64_t gSteamSemaphoreNextGeneration;
static NSString *gSteamSemaphoreEpoch;

static BOOL IsSteamSemaphoreName(const char *name) {
    if (!name || strnlen(name, 112) >= 112) return NO;
    return strncmp(name, "/BSem/", 6) == 0 ||
        strncmp(name, "/Evt/", 5) == 0 ||
        strncmp(name, "/MTX/", 5) == 0;
}

static BOOL IsSteamSemaphoreOperation(const char *operation) {
    return operation &&
        (!strcmp(operation, MACWS_STEAM_SEM_OP_OPEN) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_RECREATE) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_CLOSE) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_UNLINK) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_RESET) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_DELAY) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_TRYWAIT) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_WAIT_POLL) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_POST) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_GETVALUE) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_REGISTER_WAIT) ||
         !strcmp(operation, MACWS_STEAM_SEM_OP_NOTIFY));
}

static BOOL IsSteamMachRendezvousName(const char *name) {
    static const char prefix[] = MACWS_STEAM_MACH_RENDEZVOUS_PREFIX;
    if (!name || strncmp(name, prefix, sizeof(prefix) - 1) != 0 ||
        strnlen(name, 128) >= 128) return NO;
    const char *suffix = name + sizeof(prefix) - 1;
    if (!*suffix) return NO;
    for (const char *cursor = suffix; *cursor; cursor++) {
        if (*cursor < '0' || *cursor > '9') return NO;
    }
    return YES;
}

static BOOL IsSteamMachRendezvousOperation(const char *operation) {
    return operation &&
        (!strcmp(operation, MACWS_STEAM_MACH_OP_REGISTER) ||
         !strcmp(operation, MACWS_STEAM_MACH_OP_LOOKUP));
}

static BOOL ReplySteamMachRendezvous(xpc_object_t request, int error,
                                     mach_port_t sendPort) {
    xpc_connection_t peer = xpc_dictionary_get_remote_connection(request);
    xpc_object_t reply = xpc_dictionary_create_reply(request);
    if (!peer || !reply) return NO;
    xpc_dictionary_set_int64(reply, MACWS_STEAM_MACH_KEY_ERROR, error);
    if (error == 0 && MACH_PORT_VALID(sendPort))
        xpc_dictionary_set_mach_send(
            reply, MACWS_STEAM_MACH_KEY_PORT, sendPort);
    xpc_connection_send_message(peer, reply);
    return YES;
}

static void ServeSteamMachRendezvousRequest(xpc_object_t request,
                                            const char *operation) {
    const char *name = xpc_dictionary_get_string(
        request, MACWS_STEAM_MACH_KEY_NAME);
    if (!IsSteamMachRendezvousName(name)) {
        ReplySteamMachRendezvous(request, EINVAL, MACH_PORT_NULL);
        return;
    }
    NSString *key = @(name);
    BOOL registerOperation =
        !strcmp(operation, MACWS_STEAM_MACH_OP_REGISTER);
    mach_port_t registeredPort = registerOperation
        ? xpc_dictionary_copy_mach_send(
            request, MACWS_STEAM_MACH_KEY_PORT)
        : MACH_PORT_NULL;
    if (registerOperation && !MACH_PORT_VALID(registeredPort)) {
        ReplySteamMachRendezvous(request, EINVAL, MACH_PORT_NULL);
        return;
    }

    dispatch_async(gSteamMachRendezvousQueue, ^{
        if (registerOperation) {
            NSNumber *previous = gSteamMachRendezvousPorts[key];
            if (!previous && gSteamMachRendezvousPorts.count >= 64) {
                // PID-qualified entries cannot be reused by a later browser.
                // Keep the broker bounded across repeated failed launches.
                NSString *oldest = gSteamMachRendezvousPorts.allKeys.firstObject;
                NSNumber *stale = oldest
                    ? gSteamMachRendezvousPorts[oldest] : nil;
                if (oldest) [gSteamMachRendezvousPorts removeObjectForKey:oldest];
                if (stale && MACH_PORT_VALID(stale.unsignedIntValue))
                    (void)mach_port_deallocate(
                        mach_task_self(), stale.unsignedIntValue);
            }
            if (previous && MACH_PORT_VALID(previous.unsignedIntValue))
                (void)mach_port_deallocate(
                    mach_task_self(), previous.unsignedIntValue);
            gSteamMachRendezvousPorts[key] = @(registeredPort);
            HostLog(@"Steam Mach rendezvous registered name=%@ port=%u",
                    key, registeredPort);
            ReplySteamMachRendezvous(request, 0, MACH_PORT_NULL);
            return;
        }

        NSNumber *stored = gSteamMachRendezvousPorts[key];
        mach_port_t sendPort = stored
            ? (mach_port_t)stored.unsignedIntValue : MACH_PORT_NULL;
        if (!MACH_PORT_VALID(sendPort)) {
            ReplySteamMachRendezvous(request, ENOENT, MACH_PORT_NULL);
            return;
        }
        HostLog(@"Steam Mach rendezvous lookup name=%@ port=%u",
                key, sendPort);
        ReplySteamMachRendezvous(request, 0, sendPort);
    });
}

static BOOL WriteSteamSemaphoreWaitReply(int descriptor, int error,
                                         uint64_t generation,
                                         uint32_t value,
                                         uint64_t requestID) {
    MacWSSteamSemaphoreWaitReply reply = {
        .magic = MACWS_STEAM_SEM_WAIT_MAGIC,
        .version = MACWS_STEAM_SEM_VERSION,
        .error = error,
        .value = value,
        .generation = generation,
        .requestID = requestID,
    };
    const uint8_t *cursor = (const uint8_t *)&reply;
    size_t remaining = sizeof(reply);
    while (remaining != 0) {
        ssize_t amount = write(descriptor, cursor, remaining);
        if (amount < 0 && errno == EINTR) continue;
        if (amount <= 0) return NO;
        cursor += (size_t)amount;
        remaining -= (size_t)amount;
    }
    return YES;
}

static uint64_t SteamSemaphoreHash(const char *name) {
    uint64_t hash = UINT64_C(1469598103934665603);
    for (const unsigned char *cursor = (const unsigned char *)name;
         *cursor; cursor++) {
        hash ^= *cursor;
        hash *= UINT64_C(1099511628211);
    }
    return hash;
}

static void SteamSemaphoreHostPath(const MacWSSteamSemaphoreEntry *entry,
                                   char *path, size_t pathSize) {
    snprintf(path, pathSize,
             "/var/mnt/rootfs/private/tmp/"
             ".macws-steam-sem-%016llx-%016llx",
             (unsigned long long)SteamSemaphoreHash(entry->name),
             (unsigned long long)entry->generation);
}

static int CreateSteamSemaphoreState(MacWSSteamSemaphoreEntry *entry,
                                     uint32_t initialValue) {
    char path[PATH_MAX] = {0};
    SteamSemaphoreHostPath(entry, path, sizeof(path));
    int descriptor = open(path, O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC,
                          0600);
    if (descriptor < 0) return errno;
    MacWSSteamSemaphoreState state = {
        .magic = MACWS_STEAM_SEM_STATE_MAGIC,
        .version = MACWS_STEAM_SEM_STATE_VERSION,
        .value = initialValue,
        .revision = 1,
        .brokerGeneration = entry->generation,
    };
    strlcpy(state.name, entry->name, sizeof(state.name));
    int error = 0;
    if (fchown(descriptor, 501, 501) != 0 ||
        fchmod(descriptor, 0600) != 0 ||
        pwrite(descriptor, &state, sizeof(state), 0) !=
            (ssize_t)sizeof(state) ||
        ftruncate(descriptor, sizeof(state)) != 0)
        error = errno ?: EIO;
    if (error == 0) entry->stateDescriptor = descriptor;
    else {
        close(descriptor);
        (void)unlink(path);
    }
    return error;
}

static int LockSteamSemaphoreState(MacWSSteamSemaphoreEntry *entry,
                                   MacWSSteamSemaphoreState *state) {
    if (!entry || entry->stateDescriptor < 0 || !state) return EINVAL;
    // A blocking flock waiter in the macOS runtime was runtime-confirmed not
    // to resume after a cross-runtime unlock. Keep both sides on the same
    // nonblocking predicate. The lock spans only one fixed-size pread/pwrite.
    for (uint32_t attempt = 0; attempt < 20000; attempt++) {
        if (flock(entry->stateDescriptor, LOCK_EX | LOCK_NB) == 0) break;
        int lockError = errno;
        if (lockError != EWOULDBLOCK && lockError != EAGAIN &&
            lockError != EINTR) return lockError;
        if (attempt == 19999) return ETIMEDOUT;
        if (attempt < 32) sched_yield();
        else usleep(250);
    }
    ssize_t amount = pread(entry->stateDescriptor, state, sizeof(*state), 0);
    if (amount != (ssize_t)sizeof(*state) ||
        state->magic != MACWS_STEAM_SEM_STATE_MAGIC ||
        state->version != MACWS_STEAM_SEM_STATE_VERSION ||
        state->brokerGeneration != entry->generation ||
        strcmp(state->name, entry->name) ||
        state->waiterCount > MACWS_STEAM_SEM_WAITER_CAPACITY) {
        (void)flock(entry->stateDescriptor, LOCK_UN);
        return amount < 0 ? errno : EPROTO;
    }
    entry->value = state->value;
    return 0;
}

static int StoreAndUnlockSteamSemaphoreState(
        MacWSSteamSemaphoreEntry *entry,
        MacWSSteamSemaphoreState *state) {
    if (!entry || entry->stateDescriptor < 0 || !state) return EINVAL;
    state->revision++;
    ssize_t amount = pwrite(
        entry->stateDescriptor, state, sizeof(*state), 0);
    int result = amount == (ssize_t)sizeof(*state) ? 0 : (errno ?: EIO);
    entry->value = state->value;
    if (flock(entry->stateDescriptor, LOCK_UN) != 0 && result == 0)
        result = errno ?: EIO;
    return result;
}

static void UnlockSteamSemaphoreState(MacWSSteamSemaphoreEntry *entry) {
    if (entry && entry->stateDescriptor >= 0)
        (void)flock(entry->stateDescriptor, LOCK_UN);
}

static uint32_t SteamSemaphoreHostWaiterCount(
        const MacWSSteamSemaphoreEntry *entry) {
    if (!entry) return 0;
    uint64_t count = entry->waiterSocketCount;
    for (uint32_t index = 0; index < entry->pollingWaiterCount; index++)
        if (!entry->pollingWaiterGranted[index]) count++;
    return count > MACWS_STEAM_SEM_WAITER_CAPACITY ?
        MACWS_STEAM_SEM_WAITER_CAPACITY : (uint32_t)count;
}

static void UnlinkSteamSemaphoreState(
        const MacWSSteamSemaphoreEntry *entry) {
    char path[PATH_MAX] = {0};
    SteamSemaphoreHostPath(entry, path, sizeof(path));
    (void)unlink(path);
}

static void DestroySteamSemaphoreEntry(MacWSSteamSemaphoreEntry *entry) {
    if (!entry) return;
    for (uint32_t index = 0; index < entry->waiterCount; index++) {
        if (MACH_PORT_VALID(entry->waiterPorts[index]))
            (void)mach_port_deallocate(
                mach_task_self(), entry->waiterPorts[index]);
    }
    for (uint32_t index = 0; index < entry->waiterSocketCount; index++) {
        int descriptor = entry->waiterSockets[index];
        (void)WriteSteamSemaphoreWaitReply(
            descriptor, ECANCELED, entry->generation, entry->value,
            entry->waiterSocketRequestIDs[index]);
        close(descriptor);
    }
    if (entry->stateDescriptor >= 0) close(entry->stateDescriptor);
    free(entry);
}

static void RemoveSteamSemaphoreSocketWaiter(
        MacWSSteamSemaphoreEntry *entry, uint32_t index) {
    if (!entry || index >= entry->waiterSocketCount) return;
    entry->waiterSocketCount--;
    if (index == entry->waiterSocketCount) return;
    size_t remaining = entry->waiterSocketCount - index;
    memmove(&entry->waiterSockets[index],
            &entry->waiterSockets[index + 1],
            remaining * sizeof(entry->waiterSockets[0]));
    memmove(&entry->waiterSocketRequestIDs[index],
            &entry->waiterSocketRequestIDs[index + 1],
            remaining * sizeof(entry->waiterSocketRequestIDs[0]));
    memmove(&entry->waiterSocketIDs[index],
            &entry->waiterSocketIDs[index + 1],
            remaining * sizeof(entry->waiterSocketIDs[0]));
}

static BOOL GrantSteamSemaphoreSocketWaiter(
        MacWSSteamSemaphoreEntry *entry, BOOL diagnostics) {
    while (entry && entry->waiterSocketCount != 0) {
        int descriptor = entry->waiterSockets[0];
        uint64_t requestID = entry->waiterSocketRequestIDs[0];
        uint64_t waiter = entry->waiterSocketIDs[0];
        RemoveSteamSemaphoreSocketWaiter(entry, 0);
        BOOL delivered = WriteSteamSemaphoreWaitReply(
            descriptor, 0, entry->generation, entry->value, requestID);
        close(descriptor);
        if (!delivered) continue;
        if (diagnostics)
            HostLog(@"Steam semaphore EVFILT_READ wake generation=%llu "
                    "waiter=%llu request=%llu remaining=%u",
                    entry->generation, waiter, requestID,
                    entry->waiterSocketCount);
        return YES;
    }
    return NO;
}

static void ExpireSteamSemaphoreSocketWaiter(uint64_t generation,
                                             uint64_t requestID,
                                             BOOL diagnostics) {
    MacWSSteamSemaphoreEntry *entry =
        gSteamSemaphoreGenerations[@(generation)].pointerValue;
    if (!entry) return;
    for (uint32_t index = 0; index < entry->waiterSocketCount; index++) {
        if (entry->waiterSocketRequestIDs[index] != requestID) continue;
        int descriptor = entry->waiterSockets[index];
        uint64_t waiter = entry->waiterSocketIDs[index];
        RemoveSteamSemaphoreSocketWaiter(entry, index);
        MacWSSteamSemaphoreState state = {0};
        int stateError = LockSteamSemaphoreState(entry, &state);
        if (stateError == 0) {
            state.waiterCount = SteamSemaphoreHostWaiterCount(entry);
            stateError = StoreAndUnlockSteamSemaphoreState(entry, &state);
        }
        (void)WriteSteamSemaphoreWaitReply(
            descriptor, stateError ?: EAGAIN, entry->generation,
            entry->value, requestID);
        close(descriptor);
        if (stateError != 0)
            HostLog(@"Steam semaphore timeout state update failed "
                    "generation=%llu request=%llu error=%d",
                    entry->generation, requestID, stateError);
        if (diagnostics)
            HostLog(@"Steam semaphore EVFILT_READ timed out generation=%llu "
                    "waiter=%llu request=%llu remaining=%u",
                    entry->generation, waiter, requestID,
                    entry->waiterSocketCount);
        return;
    }
}

static mach_timebase_info_data_t gSteamSemaphoreTimebase;
static dispatch_once_t gSteamSemaphoreTimebaseOnce;

typedef struct {
    uint64_t generation;
    uint64_t requestID;
    uint64_t deadline;
    BOOL diagnostics;
} MacWSSteamSemaphoreDeadline;

#define MACWS_STEAM_SEM_DEADLINE_CAPACITY 64u
static pthread_mutex_t gSteamSemaphoreDeadlineLock =
    PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gSteamSemaphoreDeadlineCondition =
    PTHREAD_COND_INITIALIZER;
static MacWSSteamSemaphoreDeadline
    gSteamSemaphoreDeadlines[MACWS_STEAM_SEM_DEADLINE_CAPACITY];
static uint32_t gSteamSemaphoreDeadlineHead;
static uint32_t gSteamSemaphoreDeadlineCount;

static uint64_t SteamSemaphoreDeadlineAfterMicroseconds(
        uint32_t microseconds) {
    dispatch_once(&gSteamSemaphoreTimebaseOnce, ^{
        (void)mach_timebase_info(&gSteamSemaphoreTimebase);
    });
    if (gSteamSemaphoreTimebase.numer == 0 ||
        gSteamSemaphoreTimebase.denom == 0) return 0;
    uint64_t nanoseconds = (uint64_t)microseconds * UINT64_C(1000);
    __uint128_t scaled = (__uint128_t)nanoseconds *
        gSteamSemaphoreTimebase.denom + gSteamSemaphoreTimebase.numer - 1;
    uint64_t interval = (uint64_t)(scaled / gSteamSemaphoreTimebase.numer);
    uint64_t now = mach_absolute_time();
    return UINT64_MAX - now < interval ? UINT64_MAX : now + interval;
}

static void *SteamSemaphoreDeadlineThread(void *context) {
    (void)context;
    int qosResult = pthread_set_qos_class_self_np(
        QOS_CLASS_USER_INTERACTIVE, 0);
    // EVFILT_TIMER with NOTE_CRITICAL supplies the measured 10 ms deadline.
    // Do not request THREAD_TIME_CONSTRAINT_POLICY: the deadline thread sleeps
    // between sparse diagnostic requests, and the accepted policy did not
    // improve mach_wait_until wake latency in the on-device probe.
    HostLog(@"Steam semaphore deadline thread qos-result=%d", qosResult);
    int timerQueue = kqueue();
    HostLog(@"Steam semaphore deadline kqueue=%d errno=%d", timerQueue,
            timerQueue >= 0 ? 0 : errno);
    for (;;) {
        pthread_mutex_lock(&gSteamSemaphoreDeadlineLock);
        while (gSteamSemaphoreDeadlineCount == 0)
            pthread_cond_wait(&gSteamSemaphoreDeadlineCondition,
                              &gSteamSemaphoreDeadlineLock);
        MacWSSteamSemaphoreDeadline item =
            gSteamSemaphoreDeadlines[gSteamSemaphoreDeadlineHead];
        gSteamSemaphoreDeadlineHead =
            (gSteamSemaphoreDeadlineHead + 1) %
            MACWS_STEAM_SEM_DEADLINE_CAPACITY;
        gSteamSemaphoreDeadlineCount--;
        pthread_mutex_unlock(&gSteamSemaphoreDeadlineLock);
        int timerResult = -1;
        if (timerQueue >= 0) {
            struct kevent change = {0}, event = {0};
            EV_SET(&change, 1, EVFILT_TIMER,
                   EV_ADD | EV_ENABLE | EV_ONESHOT,
                   NOTE_ABSOLUTE | NOTE_MACHTIME | NOTE_CRITICAL,
                   (intptr_t)item.deadline, NULL);
            do {
                timerResult = kevent(
                    timerQueue, &change, 1, &event, 1, NULL);
            } while (timerResult < 0 && errno == EINTR);
        }
        if (timerResult != 1)
            (void)mach_wait_until(item.deadline);
        if (item.diagnostics) {
            uint64_t woke = mach_absolute_time();
            uint64_t lateTicks = woke > item.deadline ?
                woke - item.deadline : 0;
            double lateMicroseconds = gSteamSemaphoreTimebase.denom ?
                (double)lateTicks * gSteamSemaphoreTimebase.numer /
                    gSteamSemaphoreTimebase.denom / 1000.0 : -1.0;
            HostLog(@"Steam semaphore deadline woke generation=%llu "
                    "request=%llu timer-result=%d late-us=%.3f",
                    item.generation, item.requestID, timerResult,
                    lateMicroseconds);
        }
        dispatch_sync(gSteamSemaphoreQueue, ^{
            ExpireSteamSemaphoreSocketWaiter(
                item.generation, item.requestID, item.diagnostics);
        });
    }
    return NULL;
}

static BOOL StartSteamSemaphoreDeadlineThread(void) {
    pthread_attr_t attributes;
    if (pthread_attr_init(&attributes) != 0) return NO;
    (void)pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    (void)pthread_attr_set_qos_class_np(
        &attributes, QOS_CLASS_USER_INTERACTIVE, 0);
    pthread_t thread = NULL;
    int result = pthread_create(
        &thread, &attributes, SteamSemaphoreDeadlineThread, NULL);
    pthread_attr_destroy(&attributes);
    return result == 0;
}

static BOOL ScheduleSteamSemaphoreSocketTimeout(uint64_t generation,
                                                uint64_t requestID,
                                                uint32_t microseconds,
                                                BOOL diagnostics) {
    uint64_t deadline = SteamSemaphoreDeadlineAfterMicroseconds(microseconds);
    if (deadline == 0) return NO;
    // Runtime-confirmed by macws_control_probe on this host service:
    // dispatch_after(10 ms) delivered at 106.530 ms while idle. Use the same
    // absolute Mach deadline primitive on one permanent QoS-bound thread.
    // The thread sleeps without polling and at most 64 exact waiters can be
    // pending, matching the broker's existing bounded waiter storage.
    pthread_mutex_lock(&gSteamSemaphoreDeadlineLock);
    if (gSteamSemaphoreDeadlineCount >=
            MACWS_STEAM_SEM_DEADLINE_CAPACITY) {
        pthread_mutex_unlock(&gSteamSemaphoreDeadlineLock);
        return NO;
    }
    uint32_t tail = (gSteamSemaphoreDeadlineHead +
        gSteamSemaphoreDeadlineCount) % MACWS_STEAM_SEM_DEADLINE_CAPACITY;
    gSteamSemaphoreDeadlines[tail] = (MacWSSteamSemaphoreDeadline){
        .generation = generation,
        .requestID = requestID,
        .deadline = deadline,
        .diagnostics = diagnostics,
    };
    gSteamSemaphoreDeadlineCount++;
    pthread_cond_signal(&gSteamSemaphoreDeadlineCondition);
    pthread_mutex_unlock(&gSteamSemaphoreDeadlineLock);
    return YES;
}

static BOOL SteamSemaphoreDiagnosticsEnabled(xpc_object_t request) {
    return getenv("MACWS_STEAM_SEM_DIAGNOSTICS") != NULL ||
        xpc_dictionary_get_bool(request,
            MACWS_STEAM_SEM_KEY_DIAGNOSTICS);
}

static BOOL ReplySteamSemaphore(xpc_object_t request, int error,
                                uint64_t generation, BOOL created) {
    xpc_connection_t peer = xpc_dictionary_get_remote_connection(request);
    xpc_object_t reply = xpc_dictionary_create_reply(request);
    BOOL diagnostics = SteamSemaphoreDiagnosticsEnabled(request);
    if (diagnostics)
        HostLog(@"Steam semaphore reply request=%p peer=%p reply=%p "
                "error=%d generation=%llu", request, peer, reply, error,
                generation);
    if (!peer || !reply) return NO;
    xpc_dictionary_set_int64(reply, MACWS_STEAM_SEM_KEY_ERROR, error);
    if (error == 0 && generation != 0) {
        xpc_dictionary_set_uint64(reply, MACWS_STEAM_SEM_KEY_GENERATION,
                                  generation);
        xpc_dictionary_set_bool(reply, MACWS_STEAM_SEM_KEY_CREATED, created);
    }
    xpc_connection_send_message(peer, reply);
    return YES;
}

static BOOL ReplySteamSemaphoreValue(xpc_object_t request, int error,
                                     uint64_t generation, uint32_t value) {
    xpc_connection_t peer = xpc_dictionary_get_remote_connection(request);
    xpc_object_t reply = xpc_dictionary_create_reply(request);
    BOOL diagnostics = SteamSemaphoreDiagnosticsEnabled(request);
    // EAGAIN is the expected zero-value polling result. Logging every such
    // result changed the system being measured: runtime sampling showed
    // hostd at 92.8% CPU and thousands of lines per second for one generation,
    // while another connection remained on its first reply port. Preserve
    // diagnostics for state transitions and actual errors only.
    if (diagnostics && error != EAGAIN)
        HostLog(@"Steam semaphore value reply request=%p peer=%p reply=%p "
                "error=%d generation=%llu value=%u", request, peer, reply,
                error, generation, value);
    if (!peer || !reply) return NO;
    xpc_dictionary_set_int64(reply, MACWS_STEAM_SEM_KEY_ERROR, error);
    if (error == 0) {
        xpc_dictionary_set_uint64(reply, MACWS_STEAM_SEM_KEY_GENERATION,
                                  generation);
        xpc_dictionary_set_uint64(reply, MACWS_STEAM_SEM_KEY_VALUE, value);
    }
    xpc_connection_send_message(peer, reply);
    return YES;
}

static BOOL ReadSteamSemaphoreWaitRequest(
        int descriptor, MacWSSteamSemaphoreWaitRequest *request) {
    uint8_t *cursor = (uint8_t *)request;
    size_t remaining = sizeof(*request);
    while (remaining != 0) {
        ssize_t amount = read(descriptor, cursor, remaining);
        if (amount < 0 && errno == EINTR) continue;
        if (amount <= 0) return NO;
        cursor += (size_t)amount;
        remaining -= (size_t)amount;
    }
    return YES;
}

static void RemoveSteamSemaphorePollingWaiter(
        MacWSSteamSemaphoreEntry *entry, uint32_t index) {
    if (!entry || index >= entry->pollingWaiterCount) return;
    entry->pollingWaiterCount--;
    if (index == entry->pollingWaiterCount) return;
    memmove(&entry->pollingWaiters[index],
            &entry->pollingWaiters[index + 1],
            (entry->pollingWaiterCount - index) *
                sizeof(entry->pollingWaiters[0]));
    memmove(&entry->pollingWaiterGranted[index],
            &entry->pollingWaiterGranted[index + 1],
            (entry->pollingWaiterCount - index) *
                sizeof(entry->pollingWaiterGranted[0]));
}

static BOOL GrantSteamSemaphorePollingWaiter(
        MacWSSteamSemaphoreEntry *entry, BOOL diagnostics) {
    for (uint32_t index = 0; index < entry->pollingWaiterCount;) {
        if (entry->pollingWaiterGranted[index]) {
            index++;
            continue;
        }
        uint64_t waiter = entry->pollingWaiters[index];
        pid_t waiterPID = (pid_t)(waiter >> 32);
        entry->pollingWaiterGranted[index] = 1;
        if (waiterPID > 1 && kill(waiterPID, SIGUSR2) == 0) {
            if (diagnostics)
                HostLog(@"Steam semaphore FIFO grant generation=%llu "
                        "waiter=%llu pid=%d signal=%d position=%u waiters=%u",
                        entry->generation, waiter, waiterPID, SIGUSR2, index,
                        entry->pollingWaiterCount);
            return YES;
        }
        int signalError = waiterPID <= 1 ? EINVAL : errno;
        if (diagnostics)
            HostLog(@"Steam semaphore FIFO signal failed generation=%llu "
                    "waiter=%llu pid=%d errno=%d",
                    entry->generation, waiter, waiterPID, signalError);
        RemoveSteamSemaphorePollingWaiter(entry, index);
    }
    return NO;
}

static void ServeSteamSemaphoreWaitDescriptor(int descriptor) {
    int enabled = 1;
    (void)setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE,
                     &enabled, sizeof(enabled));
    struct timeval timeout = {.tv_sec = 5, .tv_usec = 0};
    (void)setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO,
                     &timeout, sizeof(timeout));

    pid_t peerPID = 0;
    socklen_t peerPIDSize = sizeof(peerPID);
    int peerResult = getsockopt(descriptor, SOL_LOCAL, LOCAL_PEERPID,
                                &peerPID, &peerPIDSize);
    if (peerResult != 0 || peerPIDSize != sizeof(peerPID) || peerPID <= 1) {
        int peerError = peerResult == 0 ? EACCES : errno;
        HostLog(@"Steam semaphore socket peer rejected fd=%d result=%d "
                "errno=%d size=%u peer=%d", descriptor, peerResult,
                peerError, peerPIDSize, peerPID);
        (void)WriteSteamSemaphoreWaitReply(
            descriptor, peerError, 0, 0, 0);
        close(descriptor);
        return;
    }

    BOOL handledRequest = NO;
    for (;;) {
        MacWSSteamSemaphoreWaitRequest request = {0};
        BOOL readRequest = ReadSteamSemaphoreWaitRequest(
            descriptor, &request);
        if (!readRequest && handledRequest) {
            // A legacy one-request client closes immediately after its reply;
            // EOF is normal during a rolling hostd/libmachook deployment.
            close(descriptor);
            return;
        }
        BOOL validRequest = readRequest &&
            request.magic == MACWS_STEAM_SEM_WAIT_MAGIC &&
            request.version == MACWS_STEAM_SEM_VERSION &&
            request.generation != 0 && !(request.reserved &
                ~MACWS_STEAM_SEM_SOCKET_FLAG_DIAGNOSTICS) &&
            request.reserved2 == 0 &&
            request.requestID != 0 &&
            (pid_t)(request.waiter >> 32) == peerPID &&
            request.operation >= MACWS_STEAM_SEM_SOCKET_WAIT_POLL &&
            request.operation <= MACWS_STEAM_SEM_SOCKET_WAIT_TIMED &&
            ((request.operation == MACWS_STEAM_SEM_SOCKET_WAIT_TIMED &&
              request.timeoutMicroseconds == 10000) ||
             (request.operation != MACWS_STEAM_SEM_SOCKET_WAIT_TIMED &&
              request.timeoutMicroseconds == 0));
        if (!validRequest) {
            int readError = readRequest ? 0 : errno;
            HostLog(@"Steam semaphore socket request rejected fd=%d read=%d "
                    "errno=%d peer=%d magic=%#x version=%u op=%u flags=%#x "
                    "generation=%llu waiter=%llu waiter_pid=%d request=%llu",
                    descriptor, readRequest, readError, peerPID, request.magic,
                    request.version, request.operation, request.reserved,
                    request.generation, request.waiter,
                    (pid_t)(request.waiter >> 32), request.requestID);
            (void)WriteSteamSemaphoreWaitReply(
                descriptor, EPROTO, request.generation, 0,
                request.requestID);
            close(descriptor);
            return;
        }
        if (!handledRequest) {
            // The first request remains bounded against a peer that connects
            // but sends no envelope. A validated Steam client may retain this
            // channel for its thread lifetime, eliminating one connect,
            // accept, dispatch allocation and close for every 10 ms poll.
            struct timeval persistentTimeout = {0};
            (void)setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO,
                             &persistentTimeout,
                             sizeof(persistentTimeout));
            handledRequest = YES;
        }

        __block BOOL descriptorRetainedByWaiter = NO;
        __block BOOL connectionFailed = NO;
        dispatch_sync(gSteamSemaphoreQueue, ^{
        BOOL diagnostics = (request.reserved &
            MACWS_STEAM_SEM_SOCKET_FLAG_DIAGNOSTICS) != 0;
        if (diagnostics && request.operation !=
                MACWS_STEAM_SEM_SOCKET_GETVALUE)
            HostLog(@"Steam semaphore socket request id=%llu op=%u "
                    "generation=%llu waiter=%llu peer=%d",
                    request.requestID, request.operation,
                    request.generation, request.waiter, peerPID);
        MacWSSteamSemaphoreEntry *entry =
            gSteamSemaphoreGenerations[@(request.generation)].pointerValue;
        if (!entry || entry->references == 0) {
            if (!WriteSteamSemaphoreWaitReply(
                    descriptor, EINVAL, request.generation, 0,
                    request.requestID))
                connectionFailed = YES;
            return;
        }
        int replyError = 0;
        uint32_t replyValue = entry->value;
        MacWSSteamSemaphoreState state = {0};
        int stateError = LockSteamSemaphoreState(entry, &state);
        BOOL stateDirty = NO;
        if (stateError != 0) {
            replyError = stateError;
        } else if (request.operation ==
                       MACWS_STEAM_SEM_SOCKET_WAIT_BLOCK ||
                   request.operation ==
                       MACWS_STEAM_SEM_SOCKET_WAIT_TIMED) {
            if (state.value != 0) {
                state.value--;
                stateDirty = YES;
            } else if (entry->waiterSocketCount >=
                       sizeof(entry->waiterSockets) /
                           sizeof(entry->waiterSockets[0])) {
                replyError = ENOSPC;
            } else {
                uint32_t index = entry->waiterSocketCount++;
                entry->waiterSockets[index] = descriptor;
                entry->waiterSocketRequestIDs[index] = request.requestID;
                entry->waiterSocketIDs[index] = request.waiter;
                state.waiterCount = SteamSemaphoreHostWaiterCount(entry);
                stateDirty = YES;
                descriptorRetainedByWaiter = YES;
                if (diagnostics)
                    HostLog(@"Steam semaphore EVFILT_READ enqueue "
                            "generation=%llu waiter=%llu request=%llu "
                            "position=%u waiters=%u",
                            entry->generation, request.waiter,
                            request.requestID, index,
                            entry->waiterSocketCount);
            }
        } else if (request.operation ==
                   MACWS_STEAM_SEM_SOCKET_WAIT_POLL) {
            if (request.waiter == 0) {
                replyError = EINVAL;
            } else {
                uint32_t index = 0;
                for (; index < entry->pollingWaiterCount; index++) {
                    if (entry->pollingWaiters[index] == request.waiter) break;
                }
                if (index == entry->pollingWaiterCount) {
                    if (index >= sizeof(entry->pollingWaiters) /
                                     sizeof(entry->pollingWaiters[0])) {
                        replyError = ENOSPC;
                    } else {
                        entry->pollingWaiters[index] = request.waiter;
                        entry->pollingWaiterGranted[index] = 0;
                        entry->pollingWaiterCount++;
                        if (state.value != 0) {
                            state.value--;
                            entry->pollingWaiterGranted[index] = 1;
                        }
                        state.waiterCount =
                            SteamSemaphoreHostWaiterCount(entry);
                        stateDirty = YES;
                        if (diagnostics)
                            HostLog(@"Steam semaphore socket FIFO enqueue "
                                    "generation=%llu waiter=%llu granted=%u "
                                    "position=%u waiters=%u",
                                    entry->generation, request.waiter,
                                    entry->pollingWaiterGranted[index], index,
                                    entry->pollingWaiterCount);
                    }
                }
                if (replyError == 0)
                    replyValue = entry->pollingWaiterGranted[index] ? 1 : 0;
            }
        } else if (request.operation ==
                   MACWS_STEAM_SEM_SOCKET_TRYWAIT) {
            BOOL consumedGrant = NO;
            if (request.waiter != 0) {
                for (uint32_t index = 0;
                     index < entry->pollingWaiterCount; index++) {
                    if (entry->pollingWaiters[index] != request.waiter ||
                        !entry->pollingWaiterGranted[index]) continue;
                    RemoveSteamSemaphorePollingWaiter(entry, index);
                    state.waiterCount =
                        SteamSemaphoreHostWaiterCount(entry);
                    consumedGrant = YES;
                    stateDirty = YES;
                    break;
                }
            }
            if (!consumedGrant) {
                if (state.value == 0) replyError = EAGAIN;
                else {
                    state.value--;
                    stateDirty = YES;
                }
            }
        } else if (request.operation == MACWS_STEAM_SEM_SOCKET_POST) {
            if (GrantSteamSemaphoreSocketWaiter(entry, diagnostics) ||
                GrantSteamSemaphorePollingWaiter(entry, diagnostics)) {
                state.waiterCount = SteamSemaphoreHostWaiterCount(entry);
                stateDirty = YES;
            } else if (state.value == MACWS_STEAM_SEM_VALUE_MAX) {
                replyError = EOVERFLOW;
            } else {
                state.value++;
                stateDirty = YES;
            }
        }

        if (stateError == 0) {
            replyValue = state.value;
            int storeError = stateDirty ?
                StoreAndUnlockSteamSemaphoreState(entry, &state) : 0;
            if (!stateDirty) UnlockSteamSemaphoreState(entry);
            if (storeError != 0) {
                replyError = storeError;
                if (descriptorRetainedByWaiter) {
                    for (uint32_t index = 0;
                         index < entry->waiterSocketCount; index++) {
                        if (entry->waiterSocketRequestIDs[index] !=
                                request.requestID) continue;
                        RemoveSteamSemaphoreSocketWaiter(entry, index);
                        break;
                    }
                    descriptorRetainedByWaiter = NO;
                }
            }
        }

        if (descriptorRetainedByWaiter) {
            if (request.operation == MACWS_STEAM_SEM_SOCKET_WAIT_TIMED &&
                !ScheduleSteamSemaphoreSocketTimeout(
                    request.generation, request.requestID,
                    request.timeoutMicroseconds, diagnostics)) {
                ExpireSteamSemaphoreSocketWaiter(
                    request.generation, request.requestID, diagnostics);
            }
            return;
        }

        if (diagnostics && request.operation !=
                MACWS_STEAM_SEM_SOCKET_GETVALUE &&
            (replyError != EAGAIN || replyValue != 0))
            HostLog(@"Steam semaphore socket reply id=%llu op=%u "
                    "generation=%llu waiter=%llu error=%d value=%u",
                    request.requestID, request.operation,
                    request.generation, request.waiter, replyError,
                    replyValue);
        if (!WriteSteamSemaphoreWaitReply(
                descriptor, replyError, entry->generation, replyValue,
                request.requestID))
            connectionFailed = YES;
        });
        if (descriptorRetainedByWaiter) return;
        if (connectionFailed) {
            close(descriptor);
            return;
        }
    }
}

static BOOL StartSteamSemaphoreWaitListener(const char *rootFS) {
    char path[sizeof(((struct sockaddr_un *)0)->sun_path)] = {0};
    int length = snprintf(path, sizeof(path), "%s%s", rootFS,
                          MACWS_STEAM_SEM_WAIT_SOCKET_PATH);
    if (length <= 0 || (size_t)length >= sizeof(path)) {
        errno = ENAMETOOLONG;
        return NO;
    }
    (void)unlink(path);
    int descriptor = socket(AF_UNIX, SOCK_STREAM, 0);
    if (descriptor < 0) return NO;
    int enabled = 1;
    (void)setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE,
                     &enabled, sizeof(enabled));

    struct sockaddr_un address = {0};
    address.sun_family = AF_UNIX;
    strlcpy(address.sun_path, path, sizeof(address.sun_path));
    struct passwd *mobileAccount = getpwnam("mobile");
    uid_t clientUID = mobileAccount ? mobileAccount->pw_uid : 501;
    gid_t clientGID = mobileAccount ? mobileAccount->pw_gid : 501;
    if (bind(descriptor, (const struct sockaddr *)&address,
             sizeof(address)) != 0 ||
        chown(path, clientUID, clientGID) != 0 ||
        chmod(path, 0600) != 0 || listen(descriptor, 64) != 0) {
        int savedError = errno;
        close(descriptor);
        (void)unlink(path);
        errno = savedError;
        return NO;
    }
    int flags = fcntl(descriptor, F_GETFL, 0);
    if (flags < 0 || fcntl(descriptor, F_SETFL, flags | O_NONBLOCK) != 0) {
        int savedError = errno;
        close(descriptor);
        (void)unlink(path);
        errno = savedError;
        return NO;
    }

    gSteamSemaphoreWaitListenerDescriptor = descriptor;
    dispatch_queue_t listenerQueue = dispatch_queue_create(
        "com.macwsguide.hostd.steam-semaphore-wait-listener",
        DISPATCH_QUEUE_SERIAL);
    gSteamSemaphoreWaitListener = dispatch_source_create(
        DISPATCH_SOURCE_TYPE_READ, (uintptr_t)descriptor, 0, listenerQueue);
    dispatch_source_set_event_handler(gSteamSemaphoreWaitListener, ^{
        for (;;) {
            int client = accept(descriptor, NULL, NULL);
            if (client < 0) {
                if (errno == EINTR) continue;
                if (errno != EAGAIN && errno != EWOULDBLOCK)
                    HostLog(@"Steam semaphore wait accept failed errno=%d",
                            errno);
                break;
            }
            // Runtime-confirmed on the real iPad: accepted descriptors inherit
            // O_NONBLOCK from this listener.  Before the client's first bytes
            // arrived, ReadSteamSemaphoreWaitRequest returned EAGAIN and the
            // server emitted an empty EPROTO envelope; Steam then reported
            // `Locked the ceiling, couldn't release the floor` for /MTX/.
            // Requests are fixed-size and SO_RCVTIMEO bounds a stalled peer,
            // so restore blocking mode on the connected descriptor before
            // reading the request.
            int clientFlags = fcntl(client, F_GETFL, 0);
            if (clientFlags < 0 ||
                fcntl(client, F_SETFL, clientFlags & ~O_NONBLOCK) != 0) {
                int savedError = errno ?: EIO;
                HostLog(@"Steam semaphore accepted socket mode failed "
                        "fd=%d errno=%d", client, savedError);
                close(client);
                continue;
            }
            // A validated client keeps one channel per calling thread. Do not
            // block the serial accept queue while that channel waits for its
            // next request. Counter mutation and reply ordering remain
            // serialized by gSteamSemaphoreQueue inside the worker.
            dispatch_async(dispatch_get_global_queue(
                QOS_CLASS_USER_INITIATED, 0), ^{
                    ServeSteamSemaphoreWaitDescriptor(client);
                });
        }
    });
    dispatch_source_set_cancel_handler(gSteamSemaphoreWaitListener, ^{
        close(descriptor);
    });
    dispatch_resume(gSteamSemaphoreWaitListener);
    HostLog(@"Steam semaphore wait listener published path=%s protocol=%u",
            path, MACWS_STEAM_SEM_VERSION);
    return YES;
}

static void ServeSteamSemaphoreRequest(xpc_object_t request,
                                       const char *operation) {
    // Keep this protocol independent of the GUI control queue. Steam's WebUI
    // handshakes can wait while another application launch is in progress;
    // applying the hostd "busy" gate here would deadlock an unrelated client.
    BOOL resetOperation = !strcmp(operation, MACWS_STEAM_SEM_OP_RESET);
    BOOL openOperation = !strcmp(operation, MACWS_STEAM_SEM_OP_OPEN);
    BOOL recreateOperation =
        !strcmp(operation, MACWS_STEAM_SEM_OP_RECREATE);
    BOOL unlinkOperation = !strcmp(operation, MACWS_STEAM_SEM_OP_UNLINK);
    BOOL delayOperation = !strcmp(operation, MACWS_STEAM_SEM_OP_DELAY);
    BOOL tryWaitOperation =
        !strcmp(operation, MACWS_STEAM_SEM_OP_TRYWAIT);
    BOOL waitPollOperation =
        !strcmp(operation, MACWS_STEAM_SEM_OP_WAIT_POLL);
    BOOL postOperation = !strcmp(operation, MACWS_STEAM_SEM_OP_POST);
    BOOL getValueOperation =
        !strcmp(operation, MACWS_STEAM_SEM_OP_GETVALUE);
    BOOL registerWaitOperation =
        !strcmp(operation, MACWS_STEAM_SEM_OP_REGISTER_WAIT);
    BOOL notifyOperation = !strcmp(operation, MACWS_STEAM_SEM_OP_NOTIFY);

    if (delayOperation) {
        uint64_t microseconds = xpc_dictionary_get_uint64(
            request, MACWS_STEAM_SEM_KEY_VALUE);
        // Runtime LLDB on the real Steam Helper showed that
        // macOS-originated nanosleep, kevent timers and thread_switch waits
        // never expire on this iOS kernel. A first host-side implementation
        // called usleep, but that blocked the broker itself in
        // __semwait_signal. Let iOS-native libdispatch own the deadline.
        //
        // This operation deliberately bypasses gSteamSemaphoreQueue. CEF can
        // issue a deadline while steam_osx is publishing a large batch of
        // logical names; deadline delivery must not depend on draining that
        // unrelated namespace traffic first.
        if (microseconds == 0 || microseconds > 100000) {
            ReplySteamSemaphore(request, EINVAL, 0, NO);
            return;
        }
        dispatch_after(dispatch_time(
            DISPATCH_TIME_NOW,
            (int64_t)(microseconds * NSEC_PER_USEC)),
            dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
                ReplySteamSemaphore(request, 0, 0, NO);
            });
        return;
    }

    dispatch_async(gSteamSemaphoreQueue, ^{
        if (resetOperation) {
            const char *epoch = xpc_dictionary_get_string(
                request, MACWS_STEAM_SEM_KEY_EPOCH);
            if (!epoch || epoch[0] == '\0' || strnlen(epoch, 128) >= 128) {
                ReplySteamSemaphore(request, EINVAL, 0, NO);
                return;
            }
            NSString *requestedEpoch = @(epoch);
            if ([gSteamSemaphoreEpoch isEqualToString:requestedEpoch]) {
                ReplySteamSemaphore(request, 0, 0, NO);
                return;
            }
            NSArray<NSValue *> *entries =
                gSteamSemaphoreGenerations.allValues.copy;
            [gSteamSemaphoreNames removeAllObjects];
            [gSteamSemaphoreGenerations removeAllObjects];
            [gSteamSemaphoreUnlinkReceipts removeAllObjects];
            for (NSValue *value in entries) {
                MacWSSteamSemaphoreEntry *entry = value.pointerValue;
                UnlinkSteamSemaphoreState(entry);
                DestroySteamSemaphoreEntry(entry);
            }
            gSteamSemaphoreEpoch = requestedEpoch;
            HostLog(@"Steam semaphore namespace reset epoch=%@ count=%lu",
                    requestedEpoch, (unsigned long)entries.count);
            ReplySteamSemaphore(request, 0, 0, NO);
            return;
        }

        const char *name = xpc_dictionary_get_string(
            request, MACWS_STEAM_SEM_KEY_NAME);
        if (openOperation || recreateOperation) {
            if (!IsSteamSemaphoreName(name)) {
                ReplySteamSemaphore(request, EINVAL, 0, NO);
                return;
            }
            BOOL created = NO;
            int flags = (int)xpc_dictionary_get_int64(
                request, MACWS_STEAM_SEM_KEY_FLAGS);
            uint64_t initialValue = xpc_dictionary_get_uint64(
                request, MACWS_STEAM_SEM_KEY_VALUE);
            NSString *key = @(name);
            MacWSSteamSemaphoreEntry *entry =
                gSteamSemaphoreNames[key].pointerValue;
            if (recreateOperation) {
                uint64_t receipt = xpc_dictionary_get_uint64(
                    request, MACWS_STEAM_SEM_KEY_GENERATION);
                NSNumber *expected = gSteamSemaphoreUnlinkReceipts[key];
                if (!(flags & O_CREAT) || !(flags & O_EXCL) || receipt == 0 ||
                    !expected || expected.unsignedLongLongValue != receipt) {
                    ReplySteamSemaphore(request, ESTALE, 0, NO);
                    return;
                }
                [gSteamSemaphoreUnlinkReceipts removeObjectForKey:key];
                uint64_t replacedGeneration = 0;
                if (entry) {
                    replacedGeneration = entry->generation;
                    [gSteamSemaphoreNames removeObjectForKey:key];
                    entry->unlinked = YES;
                    UnlinkSteamSemaphoreState(entry);
                    if (entry->references == 0) {
                        [gSteamSemaphoreGenerations
                            removeObjectForKey:@(entry->generation)];
                        DestroySteamSemaphoreEntry(entry);
                    }
                    entry = NULL;
                }
                if (SteamSemaphoreDiagnosticsEnabled(request))
                    HostLog(@"Steam semaphore atomic recreate name=%s "
                            "receipt=%llu replaced-generation=%llu",
                            name, receipt, replacedGeneration);
            }
            if (entry && (flags & O_CREAT) && (flags & O_EXCL)) {
                if (SteamSemaphoreDiagnosticsEnabled(request))
                    HostLog(@"Steam semaphore open EEXIST name=%s "
                            "flags=%#x initial=%llu generation=%llu "
                            "references=%u unlinked=%d",
                            name, flags, initialValue, entry->generation,
                            entry->references, entry->unlinked);
                ReplySteamSemaphore(request, EEXIST, 0, NO);
                return;
            }
            if (!entry && !(flags & O_CREAT)) {
                if (SteamSemaphoreDiagnosticsEnabled(request))
                    HostLog(@"Steam semaphore open ENOENT name=%s "
                            "flags=%#x initial=%llu",
                            name, flags, initialValue);
                ReplySteamSemaphore(request, ENOENT, 0, NO);
                return;
            }
            if (!entry) {
                if (initialValue > INT32_MAX) {
                    ReplySteamSemaphore(request, EINVAL, 0, NO);
                    return;
                }
                entry = calloc(1, sizeof(*entry));
                if (!entry) {
                    ReplySteamSemaphore(request, ENOMEM, 0, NO);
                    return;
                }
                entry->stateDescriptor = -1;
                entry->generation = ++gSteamSemaphoreNextGeneration;
                entry->value = (uint32_t)initialValue;
                strlcpy(entry->name, name, sizeof(entry->name));
                int createError = CreateSteamSemaphoreState(
                    entry, (uint32_t)initialValue);
                if (createError != 0) {
                    DestroySteamSemaphoreEntry(entry);
                    ReplySteamSemaphore(request, createError, 0, NO);
                    return;
                }
                NSValue *value = [NSValue valueWithPointer:entry];
                gSteamSemaphoreNames[key] = value;
                gSteamSemaphoreGenerations[@(entry->generation)] = value;
                created = YES;
            }
            if (entry->references == UINT32_MAX) {
                ReplySteamSemaphore(request, EMFILE, 0, NO);
                return;
            }
            entry->references++;
            ReplySteamSemaphore(request, 0, entry->generation, created);
            return;
        }

        if (unlinkOperation) {
            if (!IsSteamSemaphoreName(name)) {
                ReplySteamSemaphore(request, EINVAL, 0, NO);
                return;
            }
            NSString *key = @(name);
            MacWSSteamSemaphoreEntry *entry =
                gSteamSemaphoreNames[key].pointerValue;
            if (!entry) {
                ReplySteamSemaphore(request, ENOENT, 0, NO);
                return;
            }
            [gSteamSemaphoreNames removeObjectForKey:key];
            entry->unlinked = YES;
            uint64_t generation = entry->generation;
            gSteamSemaphoreUnlinkReceipts[key] = @(generation);
            UnlinkSteamSemaphoreState(entry);
            if (entry->references == 0) {
                [gSteamSemaphoreGenerations
                    removeObjectForKey:@(entry->generation)];
                DestroySteamSemaphoreEntry(entry);
            }
            ReplySteamSemaphore(request, 0, generation, NO);
            return;
        }

        uint64_t generation = xpc_dictionary_get_uint64(
            request, MACWS_STEAM_SEM_KEY_GENERATION);
        MacWSSteamSemaphoreEntry *entry =
            gSteamSemaphoreGenerations[@(generation)].pointerValue;
        if (!entry || entry->references == 0) {
            ReplySteamSemaphore(request, EINVAL, 0, NO);
            return;
        }

        uint64_t waiter = xpc_dictionary_get_uint64(
            request, MACWS_STEAM_SEM_KEY_WAITER);

        // Legacy XPC high-frequency adapter retained only for protocol
        // diagnostics. Protocol v23 clients mutate the authoritative state
        // vnode directly for uncontended value operations and use the stream
        // listener only for real waiters. Keep these diagnostic operations on
        // that same locked state transaction: entry->value is a reply/log
        // mirror, never an independent counter.
        if (tryWaitOperation) {
            MacWSSteamSemaphoreState state = {0};
            int stateError = LockSteamSemaphoreState(entry, &state);
            if (stateError != 0) {
                ReplySteamSemaphoreValue(
                    request, stateError, generation, entry->value);
                return;
            }
            if (waiter != 0) {
                for (uint32_t index = 0;
                     index < entry->pollingWaiterCount; index++) {
                    if (entry->pollingWaiters[index] != waiter ||
                        !entry->pollingWaiterGranted[index]) continue;
                    RemoveSteamSemaphorePollingWaiter(entry, index);
                    state.waiterCount =
                        SteamSemaphoreHostWaiterCount(entry);
                    stateError = StoreAndUnlockSteamSemaphoreState(
                        entry, &state);
                    ReplySteamSemaphoreValue(
                        request, stateError, generation, state.value);
                    return;
                }
            }
            if (state.value == 0) {
                // A synchronous client cannot enqueue its next poll until it
                // receives this reply. Yield once before replying so the XPC
                // listener can enqueue work from another Steam process or
                // generation; this is a fairness boundary, not a fabricated
                // timeout or semaphore token.
                UnlockSteamSemaphoreState(entry);
                sched_yield();
                ReplySteamSemaphoreValue(request, EAGAIN, generation, 0);
                return;
            }
            state.value--;
            stateError = StoreAndUnlockSteamSemaphoreState(entry, &state);
            ReplySteamSemaphoreValue(
                request, stateError, generation, state.value);
            return;
        }

        if (postOperation) {
            MacWSSteamSemaphoreState state = {0};
            int stateError = LockSteamSemaphoreState(entry, &state);
            if (stateError != 0) {
                ReplySteamSemaphoreValue(
                    request, stateError, generation, entry->value);
                return;
            }
            BOOL diagnostics = SteamSemaphoreDiagnosticsEnabled(request);
            if (GrantSteamSemaphoreSocketWaiter(entry, diagnostics) ||
                GrantSteamSemaphorePollingWaiter(entry, diagnostics)) {
                state.waiterCount = SteamSemaphoreHostWaiterCount(entry);
                stateError = StoreAndUnlockSteamSemaphoreState(entry, &state);
                ReplySteamSemaphoreValue(
                    request, stateError, generation, state.value);
                return;
            }
            if (state.value == MACWS_STEAM_SEM_VALUE_MAX) {
                UnlockSteamSemaphoreState(entry);
                ReplySteamSemaphoreValue(request, EOVERFLOW, generation,
                                         state.value);
                return;
            }
            state.value++;
            stateError = StoreAndUnlockSteamSemaphoreState(entry, &state);
            ReplySteamSemaphoreValue(
                request, stateError, generation, state.value);
            return;
        }

        if (getValueOperation) {
            MacWSSteamSemaphoreState state = {0};
            int stateError = LockSteamSemaphoreState(entry, &state);
            if (stateError == 0) UnlockSteamSemaphoreState(entry);
            ReplySteamSemaphoreValue(
                request, stateError, generation,
                stateError == 0 ? state.value : entry->value);
            return;
        }

        if (waitPollOperation) {
            if (waiter == 0) {
                ReplySteamSemaphoreValue(request, EINVAL, generation, 0);
                return;
            }
            MacWSSteamSemaphoreState state = {0};
            int stateError = LockSteamSemaphoreState(entry, &state);
            if (stateError != 0) {
                ReplySteamSemaphoreValue(
                    request, stateError, generation, entry->value);
                return;
            }
            for (uint32_t index = 0;
                 index < entry->pollingWaiterCount; index++) {
                if (entry->pollingWaiters[index] != waiter) continue;
                UnlockSteamSemaphoreState(entry);
                ReplySteamSemaphoreValue(
                    request, 0, generation,
                    entry->pollingWaiterGranted[index] ? 1 : 0);
                return;
            }
            if (entry->pollingWaiterCount >=
                sizeof(entry->pollingWaiters) /
                    sizeof(entry->pollingWaiters[0])) {
                UnlockSteamSemaphoreState(entry);
                ReplySteamSemaphoreValue(request, ENOSPC, generation, 0);
                return;
            }
            uint32_t index = entry->pollingWaiterCount++;
            entry->pollingWaiters[index] = waiter;
            if (state.value != 0) {
                state.value--;
                entry->pollingWaiterGranted[index] = 1;
            }
            state.waiterCount = SteamSemaphoreHostWaiterCount(entry);
            stateError = StoreAndUnlockSteamSemaphoreState(entry, &state);
            if (SteamSemaphoreDiagnosticsEnabled(request))
                HostLog(@"Steam semaphore FIFO enqueue generation=%llu "
                        "waiter=%llu granted=%u position=%u waiters=%u",
                        generation, waiter,
                        entry->pollingWaiterGranted[index], index,
                        entry->pollingWaiterCount);
            ReplySteamSemaphoreValue(
                request, stateError, generation,
                entry->pollingWaiterGranted[index] ? 1 : 0);
            return;
        }

        if (registerWaitOperation) {
            mach_port_t port = xpc_dictionary_copy_mach_send(
                request, MACWS_STEAM_SEM_KEY_WAIT_PORT);
            if (!MACH_PORT_VALID(port)) {
                ReplySteamSemaphore(request, EINVAL, 0, NO);
                return;
            }
            BOOL duplicate = NO;
            for (uint32_t index = 0; index < entry->waiterCount; index++) {
                if (entry->waiterPorts[index] == port) {
                    duplicate = YES;
                    break;
                }
            }
            if (duplicate) {
                (void)mach_port_deallocate(mach_task_self(), port);
            } else if (entry->waiterCount >=
                       sizeof(entry->waiterPorts) /
                           sizeof(entry->waiterPorts[0])) {
                (void)mach_port_deallocate(mach_task_self(), port);
                ReplySteamSemaphore(request, ENOSPC, 0, NO);
                return;
            } else {
                entry->waiterPorts[entry->waiterCount++] = port;
            }
            if (SteamSemaphoreDiagnosticsEnabled(request))
                HostLog(@"Steam semaphore registered wake port "
                        "generation=%llu port=%u waiters=%u",
                        generation, port, entry->waiterCount);
            ReplySteamSemaphore(request, 0, generation, NO);
            return;
        }

        if (notifyOperation) {
            mach_msg_header_t message = {0};
            message.msgh_bits = MACH_MSGH_BITS(
                MACH_MSG_TYPE_COPY_SEND, 0);
            message.msgh_size = sizeof(message);
            message.msgh_id = 0x4d5753;
            uint32_t output = 0;
            for (uint32_t index = 0; index < entry->waiterCount; index++) {
                mach_port_t port = entry->waiterPorts[index];
                message.msgh_remote_port = port;
                mach_msg_return_t sendResult = mach_msg(
                    &message, MACH_SEND_MSG | MACH_SEND_TIMEOUT,
                    sizeof(message), 0, MACH_PORT_NULL, 0,
                    MACH_PORT_NULL);
                if (sendResult == MACH_SEND_INVALID_DEST) {
                    // The failed mach_msg has already disposed the invalid
                    // destination name.  Deallocating that numeric name a
                    // second time is not a harmless KERN_INVALID_NAME on this
                    // iOS kernel: the task has a Mach-port guard and is killed
                    // with EXC_GUARD/INVALID_NAME.  Runtime witness from the
                    // production Steam bootstrap (2026-08-14):
                    //
                    //   macwshostd[98055] SIGKILL
                    //   GUARD_TYPE_MACH_PORT INVALID_NAME on mach port 35075
                    //
                    // Removing the dead destination from the waiter table is
                    // the complete ownership transition after this send
                    // result; there is no remaining right to release.
                    continue;
                }
                entry->waiterPorts[output++] = port;
            }
            entry->waiterCount = output;
            if (SteamSemaphoreDiagnosticsEnabled(request))
                HostLog(@"Steam semaphore notify generation=%llu "
                        "waiters=%u", generation, output);
            return;
        }

        entry->references--;
        if (entry->unlinked && entry->references == 0) {
            [gSteamSemaphoreGenerations removeObjectForKey:@(generation)];
            DestroySteamSemaphoreEntry(entry);
        }
        ReplySteamSemaphore(request, 0, 0, NO);
    });
}

BOOL MacWSStartSteamIPC(const char *rootFS) {
    gSteamSemaphoreQueue = dispatch_queue_create(
        "com.macwsguide.hostd.steam-semaphore", DISPATCH_QUEUE_SERIAL);
    if (!StartSteamSemaphoreDeadlineThread())
        HostLog(@"Steam semaphore deadline thread failed to start");
    gSteamMachRendezvousQueue = dispatch_queue_create(
        "com.macwsguide.hostd.steam-mach-rendezvous",
        DISPATCH_QUEUE_SERIAL);
    gSteamSemaphoreNames = [NSMutableDictionary dictionary];
    gSteamMachRendezvousPorts = [NSMutableDictionary dictionary];
    gSteamSemaphoreGenerations = [NSMutableDictionary dictionary];
    gSteamSemaphoreUnlinkReceipts = [NSMutableDictionary dictionary];
    gSteamSemaphoreNextGeneration =
        ((uint64_t)arc4random() << 32) | arc4random();
    if (gSteamSemaphoreNextGeneration == UINT64_MAX)
        gSteamSemaphoreNextGeneration = 1;
    if (!StartSteamSemaphoreWaitListener(rootFS)) {
        HostLog(@"failed to publish Steam semaphore wait listener "
                "errno=%d", errno);
        return NO;
    }
    return YES;
}

BOOL MacWSHandleSteamIPC(xpc_object_t request, const char *op) {
    if (IsSteamSemaphoreOperation(op)) {
        ServeSteamSemaphoreRequest(request, op);
        return YES;
    }
    if (IsSteamMachRendezvousOperation(op)) {
        ServeSteamMachRendezvousRequest(request, op);
        return YES;
    }
    return NO;
}
