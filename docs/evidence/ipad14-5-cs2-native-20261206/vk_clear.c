#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

#define REQUIRE(call) do { \
    VkResult result = (call); \
    if (result != VK_SUCCESS) { \
        fprintf(stderr, "%s returned %d\n", #call, result); \
        return 2; \
    } \
} while (0)

#define LOAD(name) \
    PFN_##name name = (PFN_##name)dlsym(loader, #name); \
    if (!name) { fprintf(stderr, "%s unavailable\n", #name); return 2; }

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    void *loader = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!loader) { fprintf(stderr, "%s\n", dlerror()); return 2; }
    LOAD(vkCreateInstance)
    LOAD(vkEnumeratePhysicalDevices)
    LOAD(vkGetPhysicalDeviceProperties)
    LOAD(vkGetPhysicalDeviceQueueFamilyProperties)
    LOAD(vkGetPhysicalDeviceMemoryProperties)
    LOAD(vkEnumerateDeviceExtensionProperties)
    LOAD(vkCreateDevice)
    LOAD(vkGetDeviceQueue)
    LOAD(vkCreateBuffer)
    LOAD(vkGetBufferMemoryRequirements)
    LOAD(vkAllocateMemory)
    LOAD(vkBindBufferMemory)
    LOAD(vkCreateCommandPool)
    LOAD(vkAllocateCommandBuffers)
    LOAD(vkBeginCommandBuffer)
    LOAD(vkCmdFillBuffer)
    LOAD(vkEndCommandBuffer)
    LOAD(vkQueueSubmit)
    LOAD(vkQueueWaitIdle)
    LOAD(vkMapMemory)
    LOAD(vkUnmapMemory)
    LOAD(vkDestroyCommandPool)
    LOAD(vkDestroyBuffer)
    LOAD(vkFreeMemory)
    LOAD(vkDestroyDevice)
    LOAD(vkDestroyInstance)

    VkApplicationInfo application = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "MacPad Vulkan transfer probe", .apiVersion = VK_API_VERSION_1_1,
    };
    const char *enumeration = VK_KHR_PORTABILITY_ENUMERATION_EXTENSION_NAME;
    VkInstanceCreateInfo instance_info = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .flags = VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR,
        .pApplicationInfo = &application,
        .enabledExtensionCount = 1, .ppEnabledExtensionNames = &enumeration,
    };
    VkInstance instance;
    REQUIRE(vkCreateInstance(&instance_info, NULL, &instance));
    VkPhysicalDevice physical;
    uint32_t device_count = 1;
    REQUIRE(vkEnumeratePhysicalDevices(instance, &device_count, &physical));
    if (!device_count) return 3;
    VkPhysicalDeviceProperties properties;
    vkGetPhysicalDeviceProperties(physical, &properties);
    printf("device=%s vendor=0x%x\n", properties.deviceName, properties.vendorID);

    uint32_t count = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, NULL);
    VkQueueFamilyProperties *families = calloc(count, sizeof(*families));
    if (!families) return 3;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, families);
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) ++family;
    free(families);
    if (family == count) return 3;
    float priority = 1;
    VkDeviceQueueCreateInfo queue_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = family,
        .queueCount = 1, .pQueuePriorities = &priority,
    };
    const char *portability = "VK_KHR_portability_subset";
    VkDeviceCreateInfo device_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &queue_info,
        .enabledExtensionCount = 1, .ppEnabledExtensionNames = &portability,
    };
    VkDevice device;
    REQUIRE(vkCreateDevice(physical, &device_info, NULL, &device));
    VkQueue queue;
    vkGetDeviceQueue(device, family, 0, &queue);

    VkBufferCreateInfo buffer_info = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = 4096,
        .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT, .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    VkBuffer buffer;
    REQUIRE(vkCreateBuffer(device, &buffer_info, NULL, &buffer));
    VkMemoryRequirements requirements;
    vkGetBufferMemoryRequirements(device, buffer, &requirements);
    VkPhysicalDeviceMemoryProperties memory_properties;
    vkGetPhysicalDeviceMemoryProperties(physical, &memory_properties);
    uint32_t type = 0;
    const VkMemoryPropertyFlags visible = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                          VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    while (type < memory_properties.memoryTypeCount &&
           (!(requirements.memoryTypeBits & (1u << type)) ||
            (memory_properties.memoryTypes[type].propertyFlags & visible) != visible))
        ++type;
    if (type == memory_properties.memoryTypeCount) return 3;
    VkMemoryAllocateInfo allocation = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = requirements.size, .memoryTypeIndex = type,
    };
    VkDeviceMemory memory;
    REQUIRE(vkAllocateMemory(device, &allocation, NULL, &memory));
    REQUIRE(vkBindBufferMemory(device, buffer, memory, 0));
    VkCommandPoolCreateInfo pool_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = family,
    };
    VkCommandPool pool;
    REQUIRE(vkCreateCommandPool(device, &pool_info, NULL, &pool));
    VkCommandBufferAllocateInfo command_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = pool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1,
    };
    VkCommandBuffer command;
    REQUIRE(vkAllocateCommandBuffers(device, &command_info, &command));
    VkCommandBufferBeginInfo begin = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
    REQUIRE(vkBeginCommandBuffer(command, &begin));
    const uint32_t expected = 0x42abf120;
    vkCmdFillBuffer(command, buffer, 0, buffer_info.size, expected);
    REQUIRE(vkEndCommandBuffer(command));
    VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1,
        .pCommandBuffers = &command,
    };
    REQUIRE(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    REQUIRE(vkQueueWaitIdle(queue));
    void *mapped;
    REQUIRE(vkMapMemory(device, memory, 0, buffer_info.size, 0, &mapped));
    size_t matched = 0;
    const uint32_t *words = mapped;
    for (size_t index = 0; index < buffer_info.size / sizeof(*words); ++index)
        matched += words[index] == expected;
    vkUnmapMemory(device, memory);
    printf("vulkan buffer readback matched=%zu/1024 value=0x%08x\n", matched, expected);
    vkDestroyCommandPool(device, pool, NULL);
    vkDestroyBuffer(device, buffer, NULL);
    vkFreeMemory(device, memory, NULL);
    vkDestroyDevice(device, NULL);
    vkDestroyInstance(instance, NULL);
    dlclose(loader);
    return matched == 1024 ? 0 : 4;
}
