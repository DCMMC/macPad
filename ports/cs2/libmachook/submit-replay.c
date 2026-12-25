// Local macOS executable only. The Python replay substitutes the actual
// prepared submit parser here and supplies compute and render fixtures.
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <unistd.h>
#include <string.h>
#include "macws_agx_compute_abi.h"
#define getprogname() "cs2"
typedef bool BOOL;
#define YES true
#define NO false
static bool macws_stray_agx_compat_enabled(void) {return false;}
static bool macws_agx_opcode_zero_compat_enabled(void){return true;}
static bool trace_ranges;
static bool macws_runtime_diagnostics_enabled(void) {return trace_ranges;}
static bool macws_iogpu_error_diag_enabled(void) {return trace_ranges;}
static bool macws_kcmd_stray_subtype3_diag_enabled(void){return false;}
struct macws_fast_submit_token { unsigned long long serial; };
struct macws_submit_ring_token { unsigned long long serial; };
#define macws_fast_submit_begin(...) ((struct macws_fast_submit_token){0})
#define macws_submit_ring_begin(...) ((struct macws_submit_ring_token){0})
#define macws_fast_submit_finish(...) ((void)0)
#define macws_submit_ring_finish(...) ((void)0)
#define macws_submit_hex(...) ((void)0)
#define macws_submit_save_type1(...) ((void)0)
#define macws_submit_save_segment_list(...) ((void)0)
#define macws_submit_save_kcmd(...) ((void)0)
#define macws_subtype1_semantic_field_diagnostic(...) ((void)0)
/* PREPARED_SUBMIT_IMPLEMENTATION */

#define CHECK(condition) do { \
    if (!(condition)) { fprintf(stderr, "line %d failed %s\n", __LINE__, #condition); exit(1); } \
} while (0)

enum {
    pages = 12, command_size = 0x1f0 * 2, list_size = 0x10 + 2 * 0xa0,
    compact_size = 0x1e0 * 2, entry_size = 0x38
};
static void permissions(void *at, size_t bytes, vm_prot_t access) {
    CHECK(mach_vm_protect(mach_task_self(), (uintptr_t)at, bytes,
                           FALSE, access) == KERN_SUCCESS);
}

int main(void) {
    const size_t page = vm_page_size, length = page * pages;
    CHECK(page >= 4096);
    // Use only a vacant range in this isolated test process. Do not overwrite
    // an existing mapping or depend on the host allocator's preferred range.
    mach_vm_address_t base = 0;
    kern_return_t kr = KERN_NO_SPACE;
    for (int i = 0; i < 256 && kr == KERN_NO_SPACE; i++) {
        base = UINT64_C(0xc00000000) + UINT64_C(0x100000000) * i;
        kr = mach_vm_allocate(mach_task_self(), &base, length, VM_FLAGS_FIXED);
    }
    CHECK(kr == KERN_SUCCESS && base > UINT64_C(0x800000000));
    unsigned char *area = (unsigned char *)(uintptr_t)base;
    uint64_t *block = (uint64_t *)area;
    uint64_t *owner = (uint64_t *)(area + page);
    uint64_t *state = (uint64_t *)(area + 2 * page);
    unsigned char *cmd = area + 3 * page, *list = area + 4 * page;
    unsigned char original[command_size], segments[list_size];
    CHECK(fread(original, 1, command_size, stdin) == command_size);
    CHECK(fread(segments, 1, list_size, stdin) == list_size);
    memcpy(cmd, original, command_size);
    memcpy(list, segments, list_size);
    cmd[command_size] = 0xa5;
    list[list_size] = 0x5a;
    setenv("MACWS_CS2_KCMD_CAPTURE_AB", "1", 1);
    block[4] = block[10] = (uintptr_t)owner;
    owner[0x250 / 8] = (uintptr_t)state;
    state[5] = (uintptr_t)cmd;
    state[6] = state[5] + command_size;
    state[7] = state[5] + page;
    state[0x68 / 8] = (uintptr_t)list;
    state[0x70 / 8] = (uintptr_t)list + page;
    state[0x328 / 8] = (uintptr_t)list + list_size;
    state[0x340 / 8] = 0xffffffff;
    const uint64_t before = state[6];
    uint64_t header[4] = {2, 0, 1, entry_size};
    uint64_t args[14] = {1, 2, (uintptr_t)block, (uintptr_t)(block + 6)};
    const vm_prot_t rw = VM_PROT_READ | VM_PROT_WRITE;
    #define inspect(bytes, fix) macws_inspect_agx_submit(header, 4, args, bytes, fix, 0)
    #define unchanged(bytes, fix) do { \
        struct macws_submit_diag_result r = inspect(bytes, fix); \
        CHECK(!r.fixed && state[6] == before && !memcmp(cmd, original, command_size)); \
        CHECK(state[0x328 / 8] == (uintptr_t)list + list_size && !memcmp(list, segments, list_size)); \
    } while(0)

    unchanged(entry_size, 0);
    // The diagnostic "missing" bit does not distinguish an empty span from
    // a nonempty range that runs past its allocation. Compare both while
    // plausible old command bytes are still present behind the cursor.
    trace_ranges = true;
    const uint64_t cursors[] = {state[5], state[7] + 1};
    for (size_t i = 0; i < sizeof(cursors)/sizeof(cursors[0]); ++i) {
        state[6] = cursors[i];
        struct macws_submit_diag_result out = inspect(entry_size, 1);
        CHECK(out.sequence == i + 1 && !out.fixed && !out.records);
        CHECK(state[6] == cursors[i] && !memcmp(cmd, original, command_size));
        CHECK(state[0x328 / 8] == (uintptr_t)list + list_size && !memcmp(list, segments, list_size));
    }
    trace_ranges = false;
    state[6] = before;
    for (int i = 2; i <= 4; i++) {
        permissions(area + i * page, page, VM_PROT_READ);
        unchanged(entry_size, 1);
        permissions(area + i * page, page, rw);
    }
    permissions(area, page * 2, VM_PROT_READ);

    // A hole before a valid region and a range crossing into it are invalid.
    uint64_t hole = base + 8 * page;
    CHECK(mach_vm_deallocate(mach_task_self(), hole, page) == KERN_SUCCESS);
    CHECK(!macws_agx_submit_span(hole, 32, 32, VM_PROT_READ));
    CHECK(!macws_agx_submit_span(hole - 8, 16, 16, VM_PROT_READ));
    CHECK(macws_agx_submit_span(hole - 8, 8, 8, VM_PROT_READ));
    CHECK(!macws_agx_submit_span(base, 0, page, VM_PROT_READ));
    CHECK(!macws_agx_submit_span(base, 32, 31, VM_PROT_READ));
    CHECK(!macws_agx_submit_span(0, 8, 8, VM_PROT_READ));
    args[9] = args[2];
    args[10] = args[3];
    args[2] = hole;
    args[3] = hole - 8;
    unchanged(entry_size, 1);

    // Never edit just the first object in a partial or inconsistent batch.
    args[2] = args[9];
    unchanged(entry_size - 1, 1);
    unchanged(entry_size + 1, 1);
    header[3] = 40;
    unchanged(entry_size, 1);
    header[3] = entry_size;
    header[2] = 2;
    unchanged(entry_size, 1);

    // Resolve the second entry. Its two completion blocks share one owner.
    args[2] = hole;
    struct macws_submit_diag_result result = inspect(sizeof(args), 1);
    CHECK(result.fixed == 2 && result.records == 2);
    CHECK(state[6] == (uintptr_t)cmd + compact_size);
    CHECK(state[0x328 / 8] == (uintptr_t)list + list_size);
    CHECK(!inspect(sizeof(args), 1).fixed);
    CHECK(cmd[command_size] == 0xa5 && list[list_size] == 0x5a);
    CHECK(fwrite(cmd, 1, compact_size, stdout) == compact_size);
    CHECK(fwrite(list, 1, list_size, stdout) == list_size);

    // Reuse the same high-address owner. A type-9 prefix wraps a two-entry
    // render command. A count mismatch must leave both logical ends intact.
    unsigned char wrapped[0x868], nested[0x148];
    CHECK(fread(wrapped, 1, sizeof(wrapped), stdin) == sizeof(wrapped));
    CHECK(fread(nested, 1, sizeof(nested), stdin) == sizeof(nested));
    wrapped[0x10 + 0x824] = 1;
    memcpy(cmd, wrapped, sizeof(wrapped));
    memcpy(list, nested, sizeof(nested));
    cmd[sizeof(wrapped)] = 0xa5;
    list[sizeof(nested)] = 0x5a;
    state[6] = (uintptr_t)cmd + sizeof(wrapped);
    state[0x328 / 8] = (uintptr_t)list + sizeof(nested);
    CHECK(!inspect(sizeof(args), 1).fixed);
    CHECK(!memcmp(cmd, wrapped, sizeof(wrapped)) && !memcmp(list, nested, sizeof(nested)));
    CHECK(state[6] == (uintptr_t)cmd + sizeof(wrapped));
    CHECK(state[0x328 / 8] == (uintptr_t)list + sizeof(nested));

    cmd[0x10 + 0x824] = 2;
    CHECK(inspect(sizeof(args), 1).fixed == 1);
    CHECK(state[6] == (uintptr_t)cmd + 0x838);
    CHECK(state[0x328 / 8] == (uintptr_t)list + 0x130);
    CHECK(cmd[sizeof(wrapped)] == 0xa5 && list[sizeof(nested)] == 0x5a);
    CHECK(macws_submit_bytes_are_zero(cmd + 0x838, 0x30));
    CHECK(macws_submit_bytes_are_zero(list + 0x130, 0x18));
    CHECK(!inspect(sizeof(args), 1).fixed);
    CHECK(fwrite(cmd, 1, 0x838, stdout) == 0x838);
    CHECK(fwrite(list, 1, 0x130, stdout) == 0x130);
    CHECK(mach_vm_deallocate(mach_task_self(), base, length) == KERN_SUCCESS);
    return 0;
}
