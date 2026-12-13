/*
 * WeChat 4.1.15 contains three Chromium PartitionAlloc copies. Their macOS
 * geometry is ported offline to the complete 8-GiB iOS shape, but iPadOS can
 * still return an address which is not aligned for AppEx's glued 16-GiB
 * reservation. PartitionAlloc correctly releases that result and its
 * over-allocation fallback then reaches ENOMEM. The kernel can reserve a
 * genuine 16-GiB-aligned interval when the exact, non-overwriting low-VA
 * request is made through mach_vm_map.
 *
 * Preserve the allocator invariant: adapt only the exact mmap call from an
 * exact UUID/instruction window and return a real aligned PROT_NONE mapping.
 * VM_FLAGS_OVERWRITE is deliberately absent, so a collision fails closed.
 */

#include "MacWSWeChatPageAllocator.h"

#include <dlfcn.h>
#include <errno.h>
#include <mach/mach.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#ifndef MAP_JIT
#define MAP_JIT 0x800
#endif

extern kern_return_t mach_vm_map(
    vm_map_t target_task, mach_vm_address_t *address, mach_vm_size_t size,
    mach_vm_offset_t mask, int flags, mem_entry_name_port_t object,
    memory_object_offset_t offset, boolean_t copy,
    vm_prot_t current_protection, vm_prot_t maximum_protection,
    vm_inherit_t inheritance);
extern kern_return_t mach_vm_deallocate(
    vm_map_t target, mach_vm_address_t address, mach_vm_size_t size);

/* libmmmojo UUID 4C4C4440-5555-3144-A1FA-0531763C9DEB */
static const unsigned char kLibMMMojoUUID[16] = {
    0x4c, 0x4c, 0x44, 0x40, 0x55, 0x55, 0x31, 0x44,
    0xa1, 0xfa, 0x05, 0x31, 0x76, 0x3c, 0x9d, 0xeb,
};

/* AppEx UUID 4C4C44DA-5555-3144-A1BD-EAED57C34496 */
static const unsigned char kAppExUUID[16] = {
    0x4c, 0x4c, 0x44, 0xda, 0x55, 0x55, 0x31, 0x44,
    0xa1, 0xbd, 0xea, 0xed, 0x57, 0xc3, 0x44, 0x96,
};

/* AppEx helper UUID 4C4C44E0-5555-3144-A1EF-34DB4930EC1D */
static const unsigned char kAppExHelperUUID[16] = {
    0x4c, 0x4c, 0x44, 0xe0, 0x55, 0x55, 0x31, 0x44,
    0xa1, 0xef, 0x34, 0xdb, 0x49, 0x30, 0xec, 0x1d,
};

enum {
    kLibMMMojoCallerOffset = 0x121258,
    kAppExCallerOffset = 0x6369f78,
    kAppExHelperCallerOffset = 0x1902c,
    kPartitionTag = 253,
};

static const uint32_t kLibMMMojoCallWindow[] = {
    0xaa1503e0, /* mov x0, x21 */
    0xaa1303e1, /* mov x1, x19 */
    0xaa1703e2, /* mov x2, x23 */
    0xaa1403e4, /* mov x4, x20 */
    0xd2800005, /* mov x5, #0 */
    0x94013824, /* bl  _mmap stub */
};

static bool image_has_uuid(const struct mach_header_64 *header,
                           const unsigned char expected[16]) {
    if (!header || header->magic != MH_MAGIC_64 ||
        header->cputype != CPU_TYPE_ARM64 || header->ncmds > 256 ||
        header->sizeofcmds > 65536) return false;
    const unsigned char *cursor = (const void *)(header + 1);
    const unsigned char *end = cursor + header->sizeofcmds;
    for (uint32_t index = 0; index < header->ncmds; index++) {
        if ((size_t)(end - cursor) < sizeof(struct load_command)) return false;
        const struct load_command *command = (const void *)cursor;
        if (command->cmdsize < sizeof(*command) ||
            command->cmdsize > (size_t)(end - cursor)) return false;
        if (command->cmd == LC_UUID &&
            command->cmdsize == sizeof(struct uuid_command)) {
            const struct uuid_command *uuid = (const void *)command;
            return memcmp(uuid->uuid, expected, 16) == 0;
        }
        cursor += command->cmdsize;
    }
    return false;
}

// A non-WeChat mmap call can have the same allocation shape. Subtracting a
// profile offset from its return PC does not establish a mapped image header.
// Check dyld's image identities before reading that candidate address; AppEx
// can have no dladdr name, so a path lookup alone is insufficient here.
static const struct mach_header_64 *loaded_image_at(uintptr_t base) {
    for (uint32_t index = 0; index < _dyld_image_count(); index++) {
        const struct mach_header *header = _dyld_get_image_header(index);
        if ((uintptr_t)header == base)
            return (const struct mach_header_64 *)header;
    }
    return NULL;
}

static bool exact_libmmmojo_caller_matches(void *caller) {
    Dl_info image = {0};
    if (!caller || !dladdr(caller, &image) || !image.dli_fbase ||
        !image.dli_fname) return false;
    static const char suffix[] =
        "/Applications/WeChat.app/Contents/Frameworks/libmmmojo.dylib";
    size_t path_length = strlen(image.dli_fname);
    size_t suffix_length = sizeof(suffix) - 1;
    if (path_length < suffix_length ||
        strcmp(image.dli_fname + path_length - suffix_length, suffix) != 0)
        return false;
    uintptr_t base = (uintptr_t)image.dli_fbase;
    uintptr_t return_address = (uintptr_t)caller;
    if (return_address < base ||
        return_address - base != kLibMMMojoCallerOffset) return false;
    if (!image_has_uuid((const struct mach_header_64 *)base,
                        kLibMMMojoUUID)) return false;
    const uint32_t *window = (const uint32_t *)(
        base + kLibMMMojoCallerOffset - sizeof(kLibMMMojoCallWindow));
    return memcmp(window, kLibMMMojoCallWindow,
                  sizeof(kLibMMMojoCallWindow)) == 0;
}

static bool exact_app_ex_caller_matches(void *caller) {
    uintptr_t return_address = (uintptr_t)caller;
    if (return_address < kAppExCallerOffset) return false;
    uintptr_t base = return_address - kAppExCallerOffset;
    const struct mach_header_64 *header = loaded_image_at(base);
    if (!image_has_uuid(header, kAppExUUID)) return false;

    // RE-confirmed via AppEx UUID +0x6369f64. This is the complete flag, tag
    // and call window immediately preceding the imported mmap return address.
    static const uint32_t call_window[] = {
        0x52820048, /* mov w8, #0x1002 */
        0x52830049, /* mov w9, #0x1802 */
        0x1a881123, /* csel w3, w9, w8, ne */
        0xd2800005, /* mov x5, #0 */
        0x94d4d04a, /* bl _mmap stub */
    };
    const uint32_t *window = (const uint32_t *)(
        base + kAppExCallerOffset - sizeof(call_window));
    return memcmp(window, call_window, sizeof(call_window)) == 0;
}

static bool exact_app_ex_helper_caller_matches(void *caller) {
    uintptr_t return_address = (uintptr_t)caller;
    if (return_address < kAppExHelperCallerOffset) return false;
    uintptr_t base = return_address - kAppExHelperCallerOffset;
    const struct mach_header_64 *header = loaded_image_at(base);
    if (!image_has_uuid(header, kAppExHelperUUID)) return false;

    // RE-confirmed via helper UUID +0x1900c. Lock flags, mmap arguments and
    // the exact imported-call instruction immediately before its return PC.
    static const uint32_t call_window[] = {
        0x52820048, /* mov w8, #0x1002 */
        0x52830049, /* mov w9, #0x1802 */
        0x1a881123, /* csel w3, w9, w8, ne */
        0xaa1503e0, /* mov x0, x21 */
        0xaa1303e1, /* mov x1, x19 */
        0xaa1403e4, /* mov x4, x20 */
        0xd2800005, /* mov x5, #0 */
        0x9400c910, /* bl _mmap stub */
    };
    const uint32_t *window = (const uint32_t *)(
        base + kAppExHelperCallerOffset - sizeof(call_window));
    return memcmp(window, call_window, sizeof(call_window)) == 0;
}

static bool reserve_exact_interval(mach_vm_address_t requested, size_t size,
                                   void **result_out, const char *shape,
                                   void *hint) {
    mach_vm_address_t address = requested;
    kern_return_t result = mach_vm_map(
        mach_task_self(), &address, size, 0,
        VM_FLAGS_FIXED | VM_MAKE_TAG(kPartitionTag), MACH_PORT_NULL, 0,
        FALSE, VM_PROT_NONE, VM_PROT_READ | VM_PROT_WRITE,
        VM_INHERIT_DEFAULT);
    if (result != KERN_SUCCESS || address != requested) {
        if (result == KERN_SUCCESS && address)
            (void)mach_vm_deallocate(mach_task_self(), address, size);
        dprintf(STDERR_FILENO,
                "[MacWSWeChatPA] exact-reserve failed shape=%s hint=%p "
                "size=%#zx requested=%#llx kr=%#x address=%#llx\n",
                shape, hint, size, (unsigned long long)requested, result,
                (unsigned long long)address);
        return false;
    }
    *result_out = (void *)(uintptr_t)address;
    dprintf(STDERR_FILENO,
            "[MacWSWeChatPA] exact-reserve ready shape=%s hint=%p "
            "size=%#zx address=%p\n",
            shape, hint, size, *result_out);
    return true;
}

bool MacWSWeChatTryAlignedReservation(
    void *caller, void *hint, size_t size, int protection, int flags, int fd,
    off_t offset, int mmap_error, void **result_out) {
    const int allowed_flags = MAP_PRIVATE | MAP_ANON;
    const bool common_shape = result_out && protection == PROT_NONE &&
        (flags == allowed_flags || flags == (allowed_flags | MAP_JIT)) &&
        (uint32_t)fd == 0xfd000000u && offset == 0 &&
        (mmap_error == 0 || mmap_error == ENOMEM) && hint;

    // The offline AppEx port requests one glued pair of 8-GiB pools. Try the
    // requested 32-GiB base first, then the other probe-confirmed aligned
    // interval at 16 GiB. Both attempts preserve size/alignment and refuse to
    // overwrite an existing mapping.
    const size_t app_ex_glued_size = 16ULL * 1024ULL * 1024ULL * 1024ULL;
    if (common_shape && size == app_ex_glued_size &&
        (uintptr_t)hint == 32ULL * 1024ULL * 1024ULL * 1024ULL &&
        (exact_app_ex_caller_matches(caller) ||
         exact_app_ex_helper_caller_matches(caller))) {
        static const mach_vm_address_t candidates[] = {
            32ULL * 1024ULL * 1024ULL * 1024ULL,
            16ULL * 1024ULL * 1024ULL * 1024ULL,
        };
        for (size_t index = 0;
             index < sizeof(candidates) / sizeof(candidates[0]); index++) {
            if (reserve_exact_interval(candidates[index], size, result_out,
                                       "appex-glued", hint)) return true;
        }
        return false;
    }

    // libmmmojo's offline port requests two 8-GiB pools independently. Pack
    // them into [16 GiB - one page, 32 GiB): the companion pool begins at
    // 16 GiB after its leading guard page, and the primary occupies
    // [24,32) GiB. This leaves the complete [32,48) GiB interval available
    // for AppEx's glued pair instead of scattering one pool into each slot.
    const size_t pool_size = 8ULL * 1024ULL * 1024ULL * 1024ULL;
    const size_t page_size = (size_t)getpagesize();
    bool primary = size == pool_size &&
        ((uintptr_t)hint & (pool_size - 1)) == 0;
    bool companion = page_size == 0x4000 &&
        size == pool_size + page_size &&
        ((uintptr_t)hint & (pool_size - 1)) == pool_size - page_size;
    if (!common_shape || (!primary && !companion) ||
        !exact_libmmmojo_caller_matches(caller)) return false;

    mach_vm_address_t address = primary
        ? 24ULL * 1024ULL * 1024ULL * 1024ULL
        : 16ULL * 1024ULL * 1024ULL * 1024ULL - page_size;
    return reserve_exact_interval(address, size, result_out,
                                  primary ? "libmmmojo-primary"
                                          : "libmmmojo-companion",
                                  hint);
}
