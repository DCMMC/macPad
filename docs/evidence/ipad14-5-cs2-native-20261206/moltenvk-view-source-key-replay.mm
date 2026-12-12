#import <Metal/Metal.h>
#include "MVKImage.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>

static void check(VkResult r, const char* op) {
    if (r != VK_SUCCESS) { fprintf(stderr, "%s: %d\n", op, r); exit(1); }
}
int main() { @autoreleasepool {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.apiVersion=VK_API_VERSION_1_2;
    VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ici.pApplicationInfo=&app;
    VkInstance instance; check(vkCreateInstance(&ici,nullptr,&instance),"instance");
    uint32_t count=1; VkPhysicalDevice physical; check(vkEnumeratePhysicalDevices(instance,&count,&physical),"device list");
    float priority=1; VkDeviceQueueCreateInfo q{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO}; q.queueCount=1; q.pQueuePriorities=&priority;
    const char* extension="VK_KHR_portability_subset";
    VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO}; dci.queueCreateInfoCount=1; dci.pQueueCreateInfos=&q; dci.enabledExtensionCount=1; dci.ppEnabledExtensionNames=&extension;
    VkDevice device; check(vkCreateDevice(physical,&dci,nullptr,&device),"device");
    VkPhysicalDeviceMemoryProperties props; vkGetPhysicalDeviceMemoryProperties(physical,&props);
    unsigned failures=0;
    for (bool alias : {false,true}) {
        VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO}; ci.imageType=alias?VK_IMAGE_TYPE_3D:VK_IMAGE_TYPE_2D; ci.flags=alias?VK_IMAGE_CREATE_2D_ARRAY_COMPATIBLE_BIT:0;
        ci.format=VK_FORMAT_R8G8B8A8_UNORM; ci.extent={16,16,alias?4u:1u}; ci.mipLevels=1; ci.arrayLayers=1; ci.samples=VK_SAMPLE_COUNT_1_BIT; ci.tiling=VK_IMAGE_TILING_OPTIMAL; ci.usage=VK_IMAGE_USAGE_SAMPLED_BIT|VK_IMAGE_USAGE_STORAGE_BIT;
        VkImage image; check(vkCreateImage(device,&ci,nullptr,&image),"image");
        VkMemoryRequirements req; vkGetImageMemoryRequirements(device,image,&req);
        uint32_t type=0; while (type<props.memoryTypeCount && !(req.memoryTypeBits&(1u<<type))) ++type;
        VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; alloc.allocationSize=req.size; alloc.memoryTypeIndex=type;
        VkDeviceMemory memory; check(vkAllocateMemory(device,&alloc,nullptr,&memory),"memory"); check(vkBindImageMemory(device,image,memory,0),"bind");
        VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO}; vi.image=image; vi.viewType=alias?VK_IMAGE_VIEW_TYPE_2D_ARRAY:VK_IMAGE_VIEW_TYPE_2D; vi.format=ci.format; vi.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,alias?4u:1u};
        VkImageView view; check(vkCreateImageView(device,&vi,nullptr,&view),"view");
        auto* actual=reinterpret_cast<MVKImageView*>(view);
        id<MTLTexture> first=[actual->getMTLTexture() retain]; if (!first) return 3;
        unsigned changed=0;
        for (unsigned i=0;i<100;i++) if (actual->getMTLTexture()!=first) ++changed;
        printf("%s view: %u/100 identity changes, texture=%lux%lu slices=%lu\n",alias?"heap-alias 3D-to-2D":"ordinary",changed,(unsigned long)first.width,(unsigned long)first.height,(unsigned long)first.arrayLength);
        failures+=changed;
        id<MTLDevice> metal=first.device;
        id<MTLBuffer> upload=[metal newBufferWithLength:4096 options:MTLResourceStorageModeShared];
        id<MTLBuffer> readback=[metal newBufferWithLength:4096 options:MTLResourceStorageModeShared];
        if (!upload || !readback) return 4;
        memset(upload.contents,0x2a,4096); memset(readback.contents,0,4096);
        id<MTLCommandQueue> queue=[metal newCommandQueue];
        id<MTLCommandBuffer> command=[queue commandBuffer];
        id<MTLBlitCommandEncoder> blit=[command blitCommandEncoder];
        [blit copyFromBuffer:upload sourceOffset:0 sourceBytesPerRow:256 sourceBytesPerImage:4096 sourceSize:MTLSizeMake(16,16,1) toTexture:first destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,0,0)];
        [blit copyFromTexture:first sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0) sourceSize:MTLSizeMake(16,16,1) toBuffer:readback destinationOffset:0 destinationBytesPerRow:256 destinationBytesPerImage:4096];
        [blit endEncoding]; [command commit]; [command waitUntilCompleted];
        if (command.error || command.status!=MTLCommandBufferStatusCompleted) return 5;
        unsigned matched=0;
        for (unsigned row=0;row<16;row++) for (unsigned col=0;col<64;col++) if (((unsigned char*)readback.contents)[row*256+col]==0x2a) ++matched;
        printf("%s view GPU readback: %u/1024 bytes matched\n",alias?"heap-alias":"ordinary",matched);
        if (matched!=1024) ++failures;
        [upload release]; [readback release]; [queue release];
        [first release]; vkDestroyImageView(device,view,nullptr); vkDestroyImage(device,image,nullptr); vkFreeMemory(device,memory,nullptr);
    }
    vkDestroyDevice(device,nullptr); vkDestroyInstance(instance,nullptr);
    return failures?2:0;
} }
