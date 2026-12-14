// Verify the actual argument-buffer length table after partial descriptor writes.
// A Metal blit reads the table independently of the CPU descriptor mirror.
#import <Metal/Metal.h>
#include "MVKDescriptorSet.h"
#include <vulkan/vulkan.h>

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

static void check(VkResult result, const char* operation) {
    if (result != VK_SUCCESS) {
        std::fprintf(stderr, "%s failed (%d)\n", operation, result);
        std::exit(1);
    }
}

struct Buffer {
    VkBuffer handle{};
    VkDeviceMemory memory{};
};

int main() { @autoreleasepool {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo instanceInfo{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    instanceInfo.pApplicationInfo = &app;
    VkInstance instance{};
    check(vkCreateInstance(&instanceInfo, nullptr, &instance), "create instance");
    uint32_t count = 1;
    VkPhysicalDevice physical{};
    check(vkEnumeratePhysicalDevices(instance, &count, &physical), "enumerate device");
    if (count != 1) { return 1; }

    float priority = 1;
    VkDeviceQueueCreateInfo queueInfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    queueInfo.queueCount = 1;
    queueInfo.pQueuePriorities = &priority;
    const char* subset = "VK_KHR_portability_subset";
    VkDeviceCreateInfo deviceInfo{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    deviceInfo.queueCreateInfoCount = 1;
    deviceInfo.pQueueCreateInfos = &queueInfo;
    deviceInfo.enabledExtensionCount = 1;
    deviceInfo.ppEnabledExtensionNames = &subset;
    VkDevice device{};
    check(vkCreateDevice(physical, &deviceInfo, nullptr, &device), "create device");

    std::array<Buffer, 3> buffers;
    VkPhysicalDeviceMemoryProperties memoryProperties{};
    vkGetPhysicalDeviceMemoryProperties(physical, &memoryProperties);
    constexpr VkMemoryPropertyFlags required = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                                VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    for (Buffer& buffer : buffers) {
        VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        info.size = 256;
        info.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
        check(vkCreateBuffer(device, &info, nullptr, &buffer.handle), "create buffer");
        VkMemoryRequirements requirements{};
        vkGetBufferMemoryRequirements(device, buffer.handle, &requirements);
        uint32_t type = 0;
        while (type < memoryProperties.memoryTypeCount &&
               (!(requirements.memoryTypeBits & (1u << type)) ||
                (memoryProperties.memoryTypes[type].propertyFlags & required) != required)) {
            ++type;
        }
        if (type == memoryProperties.memoryTypeCount) { return 1; }
        VkMemoryAllocateInfo allocation{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        allocation.allocationSize = requirements.size;
        allocation.memoryTypeIndex = type;
        check(vkAllocateMemory(device, &allocation, nullptr, &buffer.memory), "allocate buffer");
        check(vkBindBufferMemory(device, buffer.handle, buffer.memory, 0), "bind buffer");
    }

    VkDescriptorSetLayoutBinding binding{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 3,
                                         VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo setLayoutInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    setLayoutInfo.bindingCount = 1;
    setLayoutInfo.pBindings = &binding;
    VkDescriptorSetLayout setLayout{};
    check(vkCreateDescriptorSetLayout(device, &setLayoutInfo, nullptr, &setLayout), "create set layout");
    VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 3};
    VkDescriptorPoolCreateInfo descriptorPoolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    descriptorPoolInfo.maxSets = 1;
    descriptorPoolInfo.poolSizeCount = 1;
    descriptorPoolInfo.pPoolSizes = &size;
    VkDescriptorPool descriptorPool{};
    check(vkCreateDescriptorPool(device, &descriptorPoolInfo, nullptr, &descriptorPool), "create descriptor pool");
    VkDescriptorSetAllocateInfo setsInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    setsInfo.descriptorPool = descriptorPool;
    setsInfo.descriptorSetCount = 1;
    setsInfo.pSetLayouts = &setLayout;
    VkDescriptorSet handle{};
    check(vkAllocateDescriptorSets(device, &setsInfo, &handle), "allocate descriptor sets");

    auto *set = reinterpret_cast<MVKDescriptorSet*>(handle);
    const auto& b = set->layout->bindings()[0];
    if (b.gpuLayout != MVKDescriptorGPULayout::BufferAuxSize ||
        b.cpuLayout != MVKDescriptorCPULayout::OneID2Meta) return 3;
    auto* cpu = reinterpret_cast<MVKCPUDescriptorOneID2Meta*>(set->cpuBuffer + b.cpuOffset);
    id<MTLBuffer> table = set->gpuBufferObject;
    NSUInteger offset = set->gpuBufferOffset + set->auxIndices[b.auxIndex];
    constexpr NSUInteger bytes = 3 * sizeof(uint32_t);
    id<MTLCommandQueue> queue = [table.device newCommandQueue];
    id<MTLBuffer> readback = [table.device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
    if (!queue || !readback || offset + bytes > table.length) return 2;
    const auto* sizes = static_cast<const uint32_t*>(readback.contents);
    unsigned failures = 0;
    auto verify = [&](const char *test, uint32_t a, uint32_t b, uint32_t c) {
        id<MTLCommandBuffer> commands = [queue commandBuffer];
        id<MTLBlitCommandEncoder> blit = [commands blitCommandEncoder];
        if (!blit) std::exit(2);
        [blit copyFromBuffer:table sourceOffset:offset toBuffer:readback destinationOffset:0 size:bytes];
        [blit endEncoding];
        [commands commit];
        [commands waitUntilCompleted];
        if (commands.status != MTLCommandBufferStatusCompleted) std::exit(2);
        bool pass = cpu[0].meta.buffer.size == a && cpu[1].meta.buffer.size == b &&
                    cpu[2].meta.buffer.size == c && sizes[0] == a && sizes[1] == b && sizes[2] == c;
        printf("%s CPU=%u,%u,%u GPU=%u,%u,%u expected=%u,%u,%u %s\n", test,
               cpu[0].meta.buffer.size, cpu[1].meta.buffer.size, cpu[2].meta.buffer.size,
               sizes[0], sizes[1], sizes[2], a, b, c, pass ? "PASS" : "FAIL");
        failures += !pass;
    };
    VkDescriptorBufferInfo infos[] = {{buffers[0].handle,0,16}, {buffers[1].handle,0,32}, {buffers[2].handle,0,48}};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    w.dstSet = handle;
    w.descriptorCount = 3;
    w.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
    w.pBufferInfo = infos;
    vkUpdateDescriptorSets(device, 1, &w, 0, nullptr);
    verify("initial",16,32,48);
    w.dstArrayElement = 2;
    w.descriptorCount = 1;
    infos[2].range = 64;
    w.pBufferInfo = &infos[2];
    vkUpdateDescriptorSets(device, 1, &w, 0, nullptr);
    verify("tail",16,32,64);
    w.dstArrayElement = 1;
    w.descriptorCount = 2;
    infos[1].range = 96;
    infos[2].range = VK_WHOLE_SIZE;
    w.pBufferInfo = &infos[1];
    vkUpdateDescriptorSets(device, 1, &w, 0, nullptr);
    verify("partial+whole",16,96,256);
    [readback release];
    [queue release];
    vkDestroyDescriptorPool(device, descriptorPool, nullptr);
    vkDestroyDescriptorSetLayout(device, setLayout, nullptr);
    for (const Buffer& buffer : buffers) {
        vkDestroyBuffer(device, buffer.handle, nullptr);
        vkFreeMemory(device, buffer.memory, nullptr);
    }
    vkDestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
    return failures ? 1 : 0;
} }
