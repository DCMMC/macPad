#ifndef MACWS_WECHAT_PAGE_ALLOCATOR_H
#define MACWS_WECHAT_PAGE_ALLOCATOR_H

#include <stdbool.h>
#include <stddef.h>
#include <sys/types.h>

/*
 * Try the exact aligned-reservation operation required by the supported
 * WeChat libmmmojo PartitionAlloc image. mmap_error is zero for the preferred
 * pre-mmap attempt and ENOMEM for the exact fallback after libc fails. A true
 * result means result_out owns a real VM reservation of the requested size.
 * False leaves the caller free to run the complete original allocator path.
 */
bool MacWSWeChatTryAlignedReservation(
    void *caller, void *hint, size_t size, int protection, int flags, int fd,
    off_t offset, int mmap_error, void **result_out);

#endif
