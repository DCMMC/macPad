#include <spirv-tools/libspirv.h>
#include <vulkan/vulkan.h>

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static void check(VkResult result, const char* operation) {
    if (result != VK_SUCCESS) {
        std::fprintf(stderr, "%s failed (%d)\n", operation, result);
        std::exit(1);
    }
}

static constexpr char shader[] = R"asm(
OpCapability Shader
OpMemoryModel Logical GLSL450
OpEntryPoint GLCompute %main "main"
OpExecutionMode %main LocalSize 1 1 1
OpDecorate %Data Block
OpMemberDecorate %Data 0 Offset 0
OpDecorate %buffer DescriptorSet 0
OpDecorate %buffer Binding 0
%void = OpTypeVoid
%function = OpTypeFunction %void
%uint = OpTypeInt 32 0
%zero = OpConstant %uint 0
%one = OpConstant %uint 1
%Data = OpTypeStruct %uint
%dataPtr = OpTypePointer StorageBuffer %Data
%valuePtr = OpTypePointer StorageBuffer %uint
%buffer = OpVariable %dataPtr StorageBuffer
%main = OpFunction %void None %function
%entry = OpLabel
%value = OpAccessChain %valuePtr %buffer %zero
%before = OpLoad %uint %value
%after = OpIAdd %uint %before %one
OpStore %value %after
OpReturn
OpFunctionEnd
)asm";

struct Buffer {
    VkBuffer handle{};
    VkDeviceMemory memory{};
    uint32_t* value{};
};

int main(int argc, char** argv) {
    const bool control = argc > 1 && std::strcmp(argv[1], "separate") == 0;
    const bool copyOnly = argc > 1 && std::strcmp(argv[1], "copy-only") == 0;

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
    VkQueue queue{};
    vkGetDeviceQueue(device, 0, 0, &queue);

    std::array<Buffer, 3> buffers;
    VkPhysicalDeviceMemoryProperties memoryProperties{};
    vkGetPhysicalDeviceMemoryProperties(physical, &memoryProperties);
    constexpr VkMemoryPropertyFlags required = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                                VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    for (Buffer& buffer : buffers) {
        VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        info.size = sizeof(uint32_t);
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
        void* mapped = nullptr;
        check(vkMapMemory(device, buffer.memory, 0, VK_WHOLE_SIZE, 0, &mapped), "map buffer");
        buffer.value = static_cast<uint32_t*>(mapped);
    }

    VkDescriptorSetLayoutBinding binding{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1,
                                         VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo setLayoutInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    setLayoutInfo.bindingCount = 1;
    setLayoutInfo.pBindings = &binding;
    VkDescriptorSetLayout setLayout{};
    check(vkCreateDescriptorSetLayout(device, &setLayoutInfo, nullptr, &setLayout), "create set layout");
    std::array<VkDescriptorSetLayout, 4> setLayouts{setLayout, setLayout, setLayout, setLayout};
    VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, setLayouts.size()};
    VkDescriptorPoolCreateInfo descriptorPoolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    descriptorPoolInfo.maxSets = setLayouts.size();
    descriptorPoolInfo.poolSizeCount = 1;
    descriptorPoolInfo.pPoolSizes = &size;
    VkDescriptorPool descriptorPool{};
    check(vkCreateDescriptorPool(device, &descriptorPoolInfo, nullptr, &descriptorPool), "create descriptor pool");
    VkDescriptorSetAllocateInfo setsInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    setsInfo.descriptorPool = descriptorPool;
    setsInfo.descriptorSetCount = setLayouts.size();
    setsInfo.pSetLayouts = setLayouts.data();
    std::array<VkDescriptorSet, 4> sets{};
    check(vkAllocateDescriptorSets(device, &setsInfo, sets.data()), "allocate descriptor sets");

    std::array<VkDescriptorBufferInfo, 3> bufferInfos{};
    for (size_t i = 0; i < buffers.size(); ++i) {
        bufferInfos[i] = {buffers[i].handle, 0, sizeof(uint32_t)};
    }
    auto write = [&](size_t set, size_t buffer) {
        VkWriteDescriptorSet update{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        update.dstSet = sets[set];
        update.descriptorCount = 1;
        update.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
        update.pBufferInfo = &bufferInfos[buffer];
        return update;
    };
    auto copy = [&](size_t src, size_t dst) {
        VkCopyDescriptorSet update{VK_STRUCTURE_TYPE_COPY_DESCRIPTOR_SET};
        update.srcSet = sets[src];
        update.dstSet = sets[dst];
        update.descriptorCount = 1;
        return update;
    };
    std::array initial{write(2, 1), write(3, 2)};
    vkUpdateDescriptorSets(device, initial.size(), initial.data(), 0, nullptr);

    spv_context context = spvContextCreate(SPV_ENV_VULKAN_1_1);
    spv_binary binary = nullptr;
    spv_diagnostic diagnostic = nullptr;
    if (spvTextToBinary(context, shader, std::strlen(shader), &binary, &diagnostic) != SPV_SUCCESS) {
        spvDiagnosticPrint(diagnostic);
        return 1;
    }
    spv_const_binary_t shaderBinary{binary->code, binary->wordCount};
    if (spvValidate(context, &shaderBinary, &diagnostic) != SPV_SUCCESS) {
        spvDiagnosticPrint(diagnostic);
        return 1;
    }
    VkShaderModuleCreateInfo moduleInfo{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    moduleInfo.pCode = binary->code;
    moduleInfo.codeSize = binary->wordCount * sizeof(uint32_t);
    VkShaderModule module{};
    check(vkCreateShaderModule(device, &moduleInfo, nullptr, &module), "create shader");
    spvBinaryDestroy(binary);
    spvContextDestroy(context);

    VkPipelineLayoutCreateInfo layoutInfo{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    layoutInfo.setLayoutCount = 1;
    layoutInfo.pSetLayouts = &setLayout;
    VkPipelineLayout layout{};
    check(vkCreatePipelineLayout(device, &layoutInfo, nullptr, &layout), "create pipeline layout");
    VkComputePipelineCreateInfo pipelineInfo{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    pipelineInfo.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
    pipelineInfo.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
    pipelineInfo.stage.module = module;
    pipelineInfo.stage.pName = "main";
    pipelineInfo.layout = layout;
    VkPipeline pipeline{};
    check(vkCreateComputePipelines(device, VK_NULL_HANDLE, 1, &pipelineInfo, nullptr, &pipeline), "create compute pipeline");

    VkCommandPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    poolInfo.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    VkCommandPool pool{};
    check(vkCreateCommandPool(device, &poolInfo, nullptr, &pool), "create command pool");
    VkCommandBufferAllocateInfo commandInfo{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    commandInfo.commandPool = pool;
    commandInfo.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    commandInfo.commandBufferCount = 1;
    VkCommandBuffer command{};
    check(vkAllocateCommandBuffers(device, &commandInfo, &command), "allocate command buffer");
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &command;

    for (uint32_t iteration = 0; iteration < 100; ++iteration) {
        *buffers[0].value = 11; // A's original target, overwritten by a copy.
        *buffers[1].value = 22; // B must increment this.
        *buffers[2].value = 33; // A must increment this.
        VkWriteDescriptorSet initA = write(0, 0);
        std::array copies{copy(2, 1), copy(3, 0)};
        if (control || copyOnly) {
            vkUpdateDescriptorSets(device, 1, &initA, 0, nullptr);
            if (copyOnly) {
                vkUpdateDescriptorSets(device, 0, nullptr, copies.size(), copies.data());
            } else {
                for (const auto& descriptorCopy : copies) {
                    vkUpdateDescriptorSets(device, 0, nullptr, 1, &descriptorCopy);
                }
            }
        } else {
            vkUpdateDescriptorSets(device, 1, &initA, copies.size(), copies.data());
        }

        check(vkResetCommandBuffer(command, 0), "reset commands");
        check(vkBeginCommandBuffer(command, &begin), "begin commands");
        vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
        vkCmdBindDescriptorSets(command, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &sets[0], 0, nullptr);
        vkCmdDispatch(command, 1, 1, 1);
        vkCmdBindDescriptorSets(command, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &sets[1], 0, nullptr);
        vkCmdDispatch(command, 1, 1, 1);
        check(vkEndCommandBuffer(command), "end commands");
        check(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE), "submit");
        check(vkQueueWaitIdle(queue), "wait for GPU");
        const std::array actual{*buffers[0].value, *buffers[1].value, *buffers[2].value};
        const std::array<uint32_t, 3> expected{11, 23, 34};
        if (actual != expected) {
            std::fprintf(stderr, "iteration %u: [%u,%u,%u], expected [%u,%u,%u]\n", iteration,
                         actual[0], actual[1], actual[2], expected[0], expected[1], expected[2]);
            return 2;
        }
    }
    std::printf("100 descriptor-copy dispatch pairs matched numeric GPU readback\n");
    vkDestroyCommandPool(device, pool, nullptr);
    vkDestroyPipeline(device, pipeline, nullptr);
    vkDestroyPipelineLayout(device, layout, nullptr);
    vkDestroyShaderModule(device, module, nullptr);
    vkDestroyDescriptorPool(device, descriptorPool, nullptr);
    vkDestroyDescriptorSetLayout(device, setLayout, nullptr);
    for (const Buffer& buffer : buffers) {
        vkUnmapMemory(device, buffer.memory);
        vkDestroyBuffer(device, buffer.handle, nullptr);
        vkFreeMemory(device, buffer.memory, nullptr);
    }
    vkDestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
}
