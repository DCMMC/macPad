/*
 * Bounded CoreMIDI service/transport probe for a macOS userspace running in
 * the MacWS chroot.  Process uptime is not a MIDI witness: require a client,
 * both port directions, a virtual destination, and delivery of one exact
 * three-byte message through MIDISend before reporting success.
 */

#include <CoreFoundation/CoreFoundation.h>
#include <CoreMIDI/CoreMIDI.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static _Atomic unsigned g_delivery_count;
static _Atomic unsigned g_delivery_length;
static uint8_t g_delivery_bytes[3];

static void notification_callback(const MIDINotification *message,
                                  void *context) {
    (void)message;
    (void)context;
}

static void receive_callback(const MIDIPacketList *packets, void *context,
                             void *connection_context) {
    (void)context;
    (void)connection_context;
    if (!packets || packets->numPackets == 0) return;
    const MIDIPacket *packet = &packets->packet[0];
    unsigned length = packet->length < sizeof(g_delivery_bytes)
        ? packet->length : (unsigned)sizeof(g_delivery_bytes);
    memcpy(g_delivery_bytes, packet->data, length);
    atomic_store_explicit(&g_delivery_length, length, memory_order_release);
    atomic_fetch_add_explicit(&g_delivery_count, 1, memory_order_release);
}

static void print_status(const char *operation, OSStatus status) {
    printf("MIDI-PROBE operation=%s status=%d hex=%#x\n", operation,
           (int)status, (unsigned)status);
}

int main(void) {
    MIDIClientRef client = 0;
    MIDIPortRef input = 0;
    MIDIPortRef output = 0;
    MIDIEndpointRef destination = 0;
    OSStatus status = MIDIClientCreate(CFSTR("MacWS MIDI Probe"),
                                       notification_callback, NULL, &client);
    print_status("client-create", status);
    if (status != noErr || !client) return 2;

    status = MIDIInputPortCreate(client, CFSTR("MacWS Probe Input"),
                                 receive_callback, NULL, &input);
    print_status("input-port-create", status);
    if (status != noErr || !input) goto failed;
    status = MIDIOutputPortCreate(client, CFSTR("MacWS Probe Output"),
                                  &output);
    print_status("output-port-create", status);
    if (status != noErr || !output) goto failed;
    status = MIDIDestinationCreate(client, CFSTR("MacWS Probe Destination"),
                                   receive_callback, NULL, &destination);
    print_status("destination-create", status);
    if (status != noErr || !destination) goto failed;

    printf("MIDI-PROBE inventory devices=%lu external-devices=%lu "
           "sources=%lu destinations=%lu\n",
           (unsigned long)MIDIGetNumberOfDevices(),
           (unsigned long)MIDIGetNumberOfExternalDevices(),
           (unsigned long)MIDIGetNumberOfSources(),
           (unsigned long)MIDIGetNumberOfDestinations());

    struct {
        MIDIPacketList list;
        unsigned char storage[64];
    } packet_storage = {0};
    MIDIPacket *packet = MIDIPacketListInit(&packet_storage.list);
    const Byte note_on[] = {0x90, 0x3c, 0x64};
    packet = MIDIPacketListAdd(&packet_storage.list, sizeof(packet_storage),
                               packet, 0, sizeof(note_on), note_on);
    if (!packet) {
        print_status("packet-build", (OSStatus)-50);
        goto failed;
    }
    status = MIDISend(output, destination, &packet_storage.list);
    print_status("send", status);
    if (status != noErr) goto failed;

    const struct timespec pause = {.tv_sec = 0, .tv_nsec = 10000000};
    for (unsigned attempt = 0; attempt < 200; attempt++) {
        if (atomic_load_explicit(&g_delivery_count, memory_order_acquire) > 0)
            break;
        nanosleep(&pause, NULL);
    }
    unsigned delivered = atomic_load_explicit(&g_delivery_count,
                                               memory_order_acquire);
    unsigned length = atomic_load_explicit(&g_delivery_length,
                                           memory_order_acquire);
    printf("MIDI-PROBE delivery count=%u length=%u bytes=%02x,%02x,%02x\n",
           delivered, length, g_delivery_bytes[0], g_delivery_bytes[1],
           g_delivery_bytes[2]);
    if (delivered != 1 || length != sizeof(note_on) ||
        memcmp(g_delivery_bytes, note_on, sizeof(note_on)) != 0) goto failed;

    MIDIEndpointDispose(destination);
    MIDIPortDispose(output);
    MIDIPortDispose(input);
    MIDIClientDispose(client);
    puts("MIDI-PROBE result=PASS");
    return 0;

failed:
    if (destination) MIDIEndpointDispose(destination);
    if (output) MIDIPortDispose(output);
    if (input) MIDIPortDispose(input);
    if (client) MIDIClientDispose(client);
    puts("MIDI-PROBE result=FAIL");
    return 1;
}
