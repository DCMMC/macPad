#include <vulkan/vulkan.h>
#include <spirv-tools/libspirv.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

static void check(VkResult result, const char* step) {
    if (result != VK_SUCCESS) {
        std::fprintf(stderr, "%s failed (%d)\n", step, result);
        std::exit(1);
    }
}

static const char* shader = R"asm(
OpCapability Shader
OpCapability PhysicalStorageBufferAddresses
OpExtension "SPV_KHR_physical_storage_buffer"
OpMemoryModel PhysicalStorageBuffer64 GLSL450
OpEntryPoint GLCompute %main "main"
OpExecutionMode %main LocalSize 1 1 1
OpDecorate %Args Block
OpMemberDecorate %Args 0 Offset 0
%void = OpTypeVoid
%fn = OpTypeFunction %void
%uint = OpTypeInt 32 0
%zero = OpConstant %uint 0
%value = OpConstant %uint 305419896
%ptr_gpu = OpTypePointer PhysicalStorageBuffer %uint
%Args = OpTypeStruct %ptr_gpu
%ptr_args = OpTypePointer PushConstant %Args
%ptr_arg = OpTypePointer PushConstant %ptr_gpu
%args = OpVariable %ptr_args PushConstant
%main = OpFunction %void None %fn
%entry = OpLabel
%ptr_in = OpAccessChain %ptr_arg %args %zero
%out = OpLoad %ptr_gpu %ptr_in
OpStore %out %value Aligned 4
OpReturn
OpFunctionEnd
)asm";

struct Buffer {
    VkBuffer buffer;
    VkDeviceMemory memory;
    uint32_t* value;
    VkDeviceAddress address;
};

int main(int argc, const char** argv) {
    const char* mode = argc > 1 ? argv[1] : "combined";
    bool unboundWorkload = std::strcmp(mode, "unbound") == 0 || std::strcmp(mode, "combined") == 0;
    bool destroyWorkload = std::strcmp(mode, "destroy") == 0 || std::strcmp(mode, "combined") == 0;
    bool freeFirstWorkload = std::strcmp(mode, "free-first") == 0;
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo instanceInfo{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    instanceInfo.pApplicationInfo = &app;
    VkInstance instance;
    check(vkCreateInstance(&instanceInfo, nullptr, &instance), "instance");

    uint32_t deviceCount = 1;
    VkPhysicalDevice physical;
    check(vkEnumeratePhysicalDevices(instance, &deviceCount, &physical), "enumerate");
    if (deviceCount != 1) return 1;

    VkPhysicalDeviceBufferDeviceAddressFeatures bda{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES};
    VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &bda};
    vkGetPhysicalDeviceFeatures2(physical, &features);
    if (!bda.bufferDeviceAddress) {
        std::fprintf(stderr, "GPU does not expose Vulkan buffer addresses\n");
        return 1;
    }
    float priority = 1;
    VkDeviceQueueCreateInfo queueInfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    queueInfo.queueCount = 1;
    queueInfo.pQueuePriorities = &priority;
    const char* subset = "VK_KHR_portability_subset";
    VkDeviceCreateInfo deviceInfo{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, &bda};
    deviceInfo.queueCreateInfoCount = 1;
    deviceInfo.pQueueCreateInfos = &queueInfo;
    deviceInfo.enabledExtensionCount = 1;
    deviceInfo.ppEnabledExtensionNames = &subset;
    VkDevice device;
    check(vkCreateDevice(physical, &deviceInfo, nullptr, &device), "device");
    VkQueue queue;
    vkGetDeviceQueue(device, 0, 0, &queue);

    auto makeBuffer = [&](bool bind) {
        Buffer out{};
        VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        info.size = 256;
        info.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT;
        check(vkCreateBuffer(device, &info, nullptr, &out.buffer), "create BDA buffer");
        if (!bind) return out;

        VkMemoryRequirements req;
        vkGetBufferMemoryRequirements(device, out.buffer, &req);
        VkPhysicalDeviceMemoryProperties memoryProperties;
        vkGetPhysicalDeviceMemoryProperties(physical, &memoryProperties);
        uint32_t idx = 0;
        const auto need = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        while (idx < memoryProperties.memoryTypeCount &&
               (!(req.memoryTypeBits & (1u << idx)) ||
                (memoryProperties.memoryTypes[idx].propertyFlags & need) != need))
            ++idx;
        if (idx == memoryProperties.memoryTypeCount) std::exit(1);
        VkMemoryAllocateFlagsInfo flags{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};
        flags.flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
        VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &flags};
        alloc.allocationSize = req.size;
        alloc.memoryTypeIndex = idx;
        check(vkAllocateMemory(device, &alloc, nullptr, &out.memory), "allocate backing");
        check(vkBindBufferMemory(device, out.buffer, out.memory, 0), "bind memory");
        void* mapped;
        check(vkMapMemory(device, out.memory, 0, VK_WHOLE_SIZE, 0, &mapped), "map memory");
        out.value = static_cast<uint32_t*>(mapped);
        *out.value = 0;
        VkBufferDeviceAddressInfo addressInfo{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
        addressInfo.buffer = out.buffer;
        out.address = vkGetBufferDeviceAddress(device, &addressInfo);
        if (!out.address) std::exit(1);
        return out;
    };
    auto destroy = [&](Buffer buffer) {
        vkDestroyBuffer(device, buffer.buffer, nullptr);
        if (buffer.memory) {
            vkUnmapMemory(device, buffer.memory);
            vkFreeMemory(device, buffer.memory, nullptr);
        }
    };

    auto validator = spvContextCreate(SPV_ENV_VULKAN_1_1);
    spv_binary binary = nullptr;
    spv_diagnostic diagnostic = nullptr;
    auto assembly = spvTextToBinary(validator, shader, std::strlen(shader), &binary, &diagnostic);
    if (assembly != SPV_SUCCESS) {
        spvDiagnosticPrint(diagnostic);
        return 1;
    }
    spv_const_binary_t shaderBinary{binary->code, binary->wordCount};
    if (spvValidate(validator, &shaderBinary, &diagnostic) != SPV_SUCCESS) {
        spvDiagnosticPrint(diagnostic);
        return 1;
    }
    VkShaderModuleCreateInfo moduleInfo{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    moduleInfo.pCode = binary->code;
    moduleInfo.codeSize = binary->wordCount * sizeof(uint32_t);
    VkShaderModule module;
    check(vkCreateShaderModule(device, &moduleInfo, nullptr, &module), "shader");
    spvBinaryDestroy(binary);
    spvContextDestroy(validator);

    VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(VkDeviceAddress)};
    VkPipelineLayoutCreateInfo layoutInfo{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    layoutInfo.pushConstantRangeCount = 1;
    layoutInfo.pPushConstantRanges = &range;
    VkPipelineLayout layout;
    check(vkCreatePipelineLayout(device, &layoutInfo, nullptr, &layout), "layout");
    VkComputePipelineCreateInfo pipelineInfo{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    pipelineInfo.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
    pipelineInfo.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
    pipelineInfo.stage.module = module;
    pipelineInfo.stage.pName = "main";
    pipelineInfo.layout = layout;
    VkPipeline pipeline;
    check(vkCreateComputePipelines(device, VK_NULL_HANDLE, 1, &pipelineInfo, nullptr, &pipeline), "compute pipeline");

    VkCommandPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    poolInfo.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    VkCommandPool pool;
    check(vkCreateCommandPool(device, &poolInfo, nullptr, &pool), "command pool");
    VkCommandBufferAllocateInfo commandInfo{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    commandInfo.commandPool = pool;
    commandInfo.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    commandInfo.commandBufferCount = 1;
    VkCommandBuffer command;
    check(vkAllocateCommandBuffers(device, &commandInfo, &command), "command buffer");
    Buffer unbound = unboundWorkload ? makeBuffer(false) : Buffer{};
    auto output = makeBuffer(true);
    for (int i = 0; i < 100; i++) {
        Buffer unrelated = destroyWorkload || freeFirstWorkload ? makeBuffer(true) : Buffer{};
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        check(vkBeginCommandBuffer(command, &begin), "begin");
        vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
        vkCmdPushConstants(command, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(output.address), &output.address);
        vkCmdDispatch(command, 1, 1, 1);
        check(vkEndCommandBuffer(command), "end");
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &command;
        check(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE), "submit");
        if (destroyWorkload) destroy(unrelated);
        if (freeFirstWorkload) {
            vkUnmapMemory(device, unrelated.memory);
            vkFreeMemory(device, unrelated.memory, nullptr);
        }
        check(vkQueueWaitIdle(queue), "wait");
        if (freeFirstWorkload) vkDestroyBuffer(device, unrelated.buffer, nullptr);
        if (*output.value != 0x12345678) {
            std::fprintf(stderr, "dispatch %d wrote %#x\n", i, *output.value);
            return 1;
        }
        *output.value = 0;
    }
    destroy(output);
    if (unboundWorkload) destroy(unbound);
    vkDestroyCommandPool(device, pool, nullptr);
    vkDestroyPipeline(device, pipeline, nullptr);
    vkDestroyPipelineLayout(device, layout, nullptr);
    vkDestroyShaderModule(device, module, nullptr);
    vkDestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
    std::printf("%s: 100 indirect GPU writes validated\n", mode);
}
