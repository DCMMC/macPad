#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

extern void *dlopen(const char *, int);
extern void *dlsym(void *, const char *);
extern char *dlerror(void);
extern int printf(const char *, ...);
extern int fflush(void *);
extern void *memcpy(void *, const void *, __SIZE_TYPE__);

#define NEED(test) do { if (!(test)) { printf("failed: %s\n", #test); fflush(0); return 2; } } while (0)
#define OK(call) do { VkResult result = (call); if (result != VK_SUCCESS) { printf("%s = %d\n", #call, result); fflush(0); return 3; } } while (0)
#define SDL(sym) NEED((sym = dlsym(sdl, #sym)))
#define GLOBAL(sym) PFN_##sym sym = (PFN_##sym)vkGetInstanceProcAddr(0, #sym); NEED(sym)
#define INSTANCE(sym) PFN_##sym sym = (PFN_##sym)vkGetInstanceProcAddr(instance, #sym); NEED(sym)
#define DEVICE(sym) PFN_##sym sym = (PFN_##sym)vkGetDeviceProcAddr(device, #sym); NEED(sym)

int run(int argc, char **argv)
{
    (void)argc; (void)argv;
    void *sdl = dlopen("libSDL3.so.0", 2);
    NEED(sdl);
    _Bool (*SDL_Init)(uint32_t);
    _Bool (*SDL_Vulkan_LoadLibrary)(const char *);
    uint32_t (*SDL_CreateProperties)(void);
    _Bool (*SDL_SetStringProperty)(uint32_t, const char *, const char *);
    _Bool (*SDL_SetNumberProperty)(uint32_t, const char *, int64_t);
    _Bool (*SDL_SetBooleanProperty)(uint32_t, const char *, _Bool);
    void *(*SDL_CreateWindowWithProperties)(uint32_t);
    void (*SDL_DestroyProperties)(uint32_t);
    const char *(*SDL_GetError)(void);
    const char *const *(*SDL_Vulkan_GetInstanceExtensions)(uint32_t *);
    _Bool (*SDL_Vulkan_CreateSurface)(void *, VkInstance, const VkAllocationCallbacks *, VkSurfaceKHR *);
    void (*SDL_DestroyWindow)(void *);
    _Bool (*SDL_PollEvent)(void *);
    void (*SDL_Delay)(uint32_t);
    void (*SDL_Quit)(void);
    SDL(SDL_Init); SDL(SDL_Vulkan_LoadLibrary); SDL(SDL_GetError);
    SDL(SDL_CreateProperties); SDL(SDL_SetStringProperty); SDL(SDL_SetNumberProperty);
    SDL(SDL_SetBooleanProperty); SDL(SDL_CreateWindowWithProperties); SDL(SDL_DestroyProperties);
    SDL(SDL_Vulkan_GetInstanceExtensions); SDL(SDL_Vulkan_CreateSurface);
    SDL(SDL_DestroyWindow); SDL(SDL_PollEvent); SDL(SDL_Delay); SDL(SDL_Quit);
    NEED(SDL_Init(0x20));
    if (!SDL_Vulkan_LoadLibrary(0)) {
        printf("SDL_Vulkan_LoadLibrary: %s\n", SDL_GetError()); return 4;
    }
    uint32_t windowProperties = SDL_CreateProperties();
    NEED(windowProperties);
    NEED(SDL_SetStringProperty(windowProperties,"SDL.window.create.title","MacPad Vulkan presentation control"));
    NEED(SDL_SetNumberProperty(windowProperties,"SDL.window.create.width",400));
    NEED(SDL_SetNumberProperty(windowProperties,"SDL.window.create.height",240));
    NEED(SDL_SetBooleanProperty(windowProperties,"SDL.window.create.vulkan",1));
    void *window = SDL_CreateWindowWithProperties(windowProperties);
    SDL_DestroyProperties(windowProperties);
    NEED(window);
    void *vulkan = dlopen("libvulkan.so.1", 2);
    NEED(vulkan);
    PFN_vkGetInstanceProcAddr vkGetInstanceProcAddr = (PFN_vkGetInstanceProcAddr)dlsym(vulkan, "vkGetInstanceProcAddr");
    NEED(vkGetInstanceProcAddr);
    GLOBAL(vkCreateInstance);
    uint32_t required = 0;
    const char *const *sdlExt = SDL_Vulkan_GetInstanceExtensions(&required);
    NEED(sdlExt && required < 16);
    const char *extensions[17];
    for (uint32_t i = 0; i < required; i++) extensions[i] = sdlExt[i];
    extensions[required++] = VK_KHR_PORTABILITY_ENUMERATION_EXTENSION_NAME;
    VkInstanceCreateInfo ic = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .flags = VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR,
        .enabledExtensionCount = required, .ppEnabledExtensionNames = extensions,
    };
    VkInstance instance;
    OK(vkCreateInstance(&ic, 0, &instance));
    VkSurfaceKHR surface;
    NEED(SDL_Vulkan_CreateSurface(window, instance, 0, &surface));
    printf("SDL_SURFACE ready\n"); fflush(0);
    INSTANCE(vkEnumeratePhysicalDevices); INSTANCE(vkGetPhysicalDeviceSurfaceSupportKHR);
    INSTANCE(vkGetPhysicalDeviceSurfaceCapabilitiesKHR); INSTANCE(vkGetPhysicalDeviceSurfaceFormatsKHR);
    INSTANCE(vkGetPhysicalDeviceQueueFamilyProperties); INSTANCE(vkCreateDevice);
    INSTANCE(vkGetDeviceProcAddr); INSTANCE(vkDestroyInstance); INSTANCE(vkDestroySurfaceKHR);
    VkPhysicalDevice physical;
    uint32_t count = 1;
    OK(vkEnumeratePhysicalDevices(instance, &count, &physical));
    NEED(count == 1);
    VkQueueFamilyProperties queues[32]; count = 32;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, queues);
    uint32_t family = 0;
    for (; family < count; family++) {
        VkBool32 present = 0;
        OK(vkGetPhysicalDeviceSurfaceSupportKHR(physical, family, surface, &present));
        if (present && (queues[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) break;
    }
    NEED(family < count);
    const float priority = 1.0f;
    VkDeviceQueueCreateInfo qc = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = family, .queueCount = 1, .pQueuePriorities = &priority,
    };
    const char *deviceExt[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME, "VK_KHR_portability_subset" };
    VkDeviceCreateInfo dc = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1, .pQueueCreateInfos = &qc,
        .enabledExtensionCount = 2, .ppEnabledExtensionNames = deviceExt,
    };
    VkDevice device;
    OK(vkCreateDevice(physical, &dc, 0, &device));
    DEVICE(vkGetDeviceQueue); DEVICE(vkCreateSwapchainKHR); DEVICE(vkGetSwapchainImagesKHR);
    DEVICE(vkCreateSemaphore); DEVICE(vkAcquireNextImageKHR); DEVICE(vkCreateCommandPool);
    DEVICE(vkAllocateCommandBuffers); DEVICE(vkBeginCommandBuffer); DEVICE(vkCmdPipelineBarrier);
    DEVICE(vkCmdClearColorImage); DEVICE(vkEndCommandBuffer); DEVICE(vkQueueSubmit);
    DEVICE(vkQueuePresentKHR); DEVICE(vkQueueWaitIdle); DEVICE(vkDestroySemaphore);
    DEVICE(vkDestroyCommandPool); DEVICE(vkDestroySwapchainKHR); DEVICE(vkDestroyDevice);
    VkSurfaceCapabilitiesKHR caps;
    OK(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(physical, surface, &caps));
    count = 0;
    OK(vkGetPhysicalDeviceSurfaceFormatsKHR(physical, surface, &count, 0));
    NEED(count && count <= 128);
    VkSurfaceFormatKHR formats[128];
    OK(vkGetPhysicalDeviceSurfaceFormatsKHR(physical, surface, &count, formats));
    NEED(count && (caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_DST_BIT));
    VkExtent2D extent = caps.currentExtent.width == 0xffffffffU ?
        (VkExtent2D){400,240} : caps.currentExtent;
    VkSwapchainCreateInfoKHR sc = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = surface, .minImageCount = caps.minImageCount,
        .imageFormat = formats[0].format, .imageColorSpace = formats[0].colorSpace,
        .imageExtent = extent, .imageArrayLayers = 1, .imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT,
        .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE, .preTransform = caps.currentTransform,
        .compositeAlpha = (VkCompositeAlphaFlagBitsKHR)(caps.supportedCompositeAlpha & -caps.supportedCompositeAlpha),
        .presentMode = VK_PRESENT_MODE_FIFO_KHR, .clipped = VK_TRUE,
    };
    VkSwapchainKHR swap;
    OK(vkCreateSwapchainKHR(device, &sc, 0, &swap));
    VkImage images[16]; count = 16;
    OK(vkGetSwapchainImagesKHR(device, swap, &count, images));
    VkQueue queue;
    vkGetDeviceQueue(device, family, 0, &queue);
    VkSemaphoreCreateInfo si = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore acquire, finished;
    OK(vkCreateSemaphore(device, &si, 0, &acquire));
    OK(vkCreateSemaphore(device, &si, 0, &finished));
    uint32_t index;
    OK(vkAcquireNextImageKHR(device, swap, 2000000000, acquire, VK_NULL_HANDLE, &index));
    NEED(index < count);
    VkCommandPoolCreateInfo pc = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = family};
    VkCommandPool pool; OK(vkCreateCommandPool(device, &pc, 0, &pool));
    VkCommandBufferAllocateInfo ac = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = pool, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1,
    };
    VkCommandBuffer c;
    OK(vkAllocateCommandBuffers(device, &ac, &c));
    VkCommandBufferBeginInfo bi = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    OK(vkBeginCommandBuffer(c, &bi));
    VkImageMemoryBarrier b = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
        .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
        .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
        .image = images[index], .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1},
    };
    vkCmdPipelineBarrier(c,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,0,0,0,1,&b);
    VkClearColorValue color = {.float32={0.18f,0.65f,0.23f,1.0f}};
    vkCmdClearColorImage(c, images[index], b.newLayout, &color, 1, &b.subresourceRange);
    b.oldLayout = b.newLayout; b.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
    b.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; b.dstAccessMask = 0;
    vkCmdPipelineBarrier(c,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,0,0,0,0,0,1,&b);
    OK(vkEndCommandBuffer(c));
    VkPipelineStageFlags wait = VK_PIPELINE_STAGE_TRANSFER_BIT;
    VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = 1, .pWaitSemaphores = &acquire, .pWaitDstStageMask = &wait,
        .commandBufferCount = 1, .pCommandBuffers = &c, .signalSemaphoreCount = 1, .pSignalSemaphores = &finished,
    };
    OK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    VkPresentInfoKHR present = {
        .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
        .waitSemaphoreCount = 1, .pWaitSemaphores = &finished, .swapchainCount = 1, .pSwapchains = &swap, .pImageIndices = &index,
    };
    OK(vkQueuePresentKHR(queue, &present));
    OK(vkQueueWaitIdle(queue));
    printf("SDL_VULKAN presented %ux%u image=%u\n", extent.width, extent.height, index); fflush(0);
    for (int n = 0; n < 140; n++) {
        uint64_t event[16];
        while (SDL_PollEvent(event)) {}
        SDL_Delay(80);
    }
    vkDestroySemaphore(device, finished, 0); vkDestroySemaphore(device, acquire, 0);
    vkDestroyCommandPool(device, pool, 0); vkDestroySwapchainKHR(device, swap, 0);
    vkDestroyDevice(device, 0); vkDestroySurfaceKHR(instance, surface, 0); vkDestroyInstance(instance, 0);
    SDL_DestroyWindow(window); SDL_Quit();
    return 42;
}
