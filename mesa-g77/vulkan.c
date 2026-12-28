/* SPDX-License-Identifier: MIT */
/* Offscreen PanVK check. A no-op DRM shim can only exercise recording. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <vulkan/vulkan.h>
#include "vert.h"
#include "frag.h"
#include "comp.h"

#define CHECK(expr)                                                                                \
    do {                                                                                           \
        if (!(expr)) {                                                                             \
            fprintf(stderr, "failed %s at line %d\n", #expr, __LINE__);                            \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)
#define VK(expr)                                                                                   \
    do {                                                                                           \
        VkResult r = (expr);                                                                       \
        if (r != VK_SUCCESS) {                                                                     \
            fprintf(stderr, "VkResult %d at line %d\n", r, __LINE__);                              \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)
static VkDevice dev;
static VkPhysicalDevice gpu;

static VkDeviceMemory allocate(VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
    VkPhysicalDeviceMemoryProperties mem;
    vkGetPhysicalDeviceMemoryProperties(gpu, &mem);
    uint32_t i;
    for (i = 0; i < mem.memoryTypeCount; i++)
        if ((req.memoryTypeBits & (1u << i)) && (mem.memoryTypes[i].propertyFlags & flags) == flags)
            break;
    CHECK(i < mem.memoryTypeCount);
    VkMemoryAllocateInfo info = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                 .allocationSize = req.size,
                                 .memoryTypeIndex = i};
    VkDeviceMemory out;
    VK(vkAllocateMemory(dev, &info, NULL, &out));
    return out;
}

static VkPipelineShaderStageCreateInfo stage(VkShaderStageFlagBits kind, const uint32_t *code,
                                             size_t size) {
    VkShaderModuleCreateInfo info = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, .pCode = code, .codeSize = size};
    VkShaderModule module;
    VK(vkCreateShaderModule(dev, &info, NULL, &module));
    return (VkPipelineShaderStageCreateInfo){
        .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
        .stage = kind,
        .module = module,
        .pName = "main"};
}

static uint64_t clock_ns(clockid_t clock) {
    struct timespec t;
    CHECK(!clock_gettime(clock, &t));
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static int compare_ns(const void *a, const void *b) {
    uint64_t left = *(const uint64_t *)a, right = *(const uint64_t *)b;
    return (left > right) - (left < right);
}

static void report(const char *name, uint64_t *samples, unsigned count) {
    qsort(samples, count, sizeof(*samples), compare_ns);
    printf("%s median %.1f us, p95 %.1f us\n", name, samples[count / 2] / 1e3,
           samples[(count * 95 - 1) / 100] / 1e3);
}

int main(int argc, char **argv) {
    int offline = argc == 2 && !strcmp(argv[1], "--record-only");
    int replay = argc == 2 && !strcmp(argv[1], "--replay");
    CHECK(argc == 1 || offline || replay);
    int core14 = !offline;
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
                             .apiVersion = core14 ? VK_API_VERSION_1_4 : VK_API_VERSION_1_3};
    VkInstanceCreateInfo instance_info = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                                          .pApplicationInfo = &app};
    VkInstance instance;
    VK(vkCreateInstance(&instance_info, NULL, &instance));
    uint32_t n = 16;
    VkPhysicalDevice gpus[16];

    VK(vkEnumeratePhysicalDevices(instance, &n, gpus));
    for (uint32_t i = 0; i < n; i++) {
        VkPhysicalDeviceDriverProperties driver = {
            .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
        VkPhysicalDeviceProperties2 p = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,
                                         .pNext = &driver};
        vkGetPhysicalDeviceProperties2(gpus[i], &p);
        if (p.properties.deviceID == 0x90800011 && driver.driverID == VK_DRIVER_ID_MESA_PANVK) {
            printf("%s | %s | %s\n", p.properties.deviceName, driver.driverName, driver.driverInfo);
            gpu = gpus[i];
            break;
        }
    }
    CHECK(gpu);
    VkQueueFamilyProperties queues[16];
    n = 16;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, queues);
    uint32_t family = 0;
    const unsigned required = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
    while (family < n && (queues[family].queueFlags & required) != required)
        family++;
    CHECK(family < n);
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    int timed = props.limits.timestampComputeAndGraphics;
    CHECK(VK_API_VERSION_MAJOR(props.apiVersion) == 1);
    CHECK(VK_API_VERSION_MINOR(props.apiVersion) == (core14 ? 4u : 3u));
    printf("Vulkan %u.%u.%u\n", VK_API_VERSION_MAJOR(props.apiVersion),
           VK_API_VERSION_MINOR(props.apiVersion), VK_API_VERSION_PATCH(props.apiVersion));
    if (!offline || timed) {
        CHECK(timed && queues[family].timestampValidBits == 64);
        CHECK(props.limits.timestampPeriod > 0);
    }
    float priority = 1;
    VkDeviceQueueCreateInfo qci = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                   .queueFamilyIndex = family,
                                   .queueCount = 1,
                                   .pQueuePriorities = &priority};
    VkPhysicalDeviceDynamicRenderingFeatures dr = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DYNAMIC_RENDERING_FEATURES,
        .dynamicRendering = VK_TRUE};
    VkPhysicalDeviceSynchronization2Features sync = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SYNCHRONIZATION_2_FEATURES,
        .synchronization2 = VK_TRUE};
    VkPhysicalDeviceVulkan14Features features14 = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_4_FEATURES};
    if (core14) {
        VkPhysicalDeviceFeatures2 f = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,
                                       .pNext = &features14};
        vkGetPhysicalDeviceFeatures2(gpu, &f);
        CHECK(features14.pushDescriptor && features14.hostImageCopy &&
              features14.indexTypeUint8 && features14.dynamicRenderingLocalRead &&
              features14.maintenance5 && features14.maintenance6);
        features14 = (VkPhysicalDeviceVulkan14Features){
            .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_4_FEATURES,
            .pushDescriptor = VK_TRUE,
            .hostImageCopy = VK_TRUE,
            .indexTypeUint8 = VK_TRUE,
            .maintenance5 = VK_TRUE};
        sync.pNext = &features14;
    }
    dr.pNext = &sync;
    VkDeviceCreateInfo device_info = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                                      .pNext = &dr,
                                      .queueCreateInfoCount = 1,
                                      .pQueueCreateInfos = &qci};
    VK(vkCreateDevice(gpu, &device_info, NULL, &dev));
#ifdef __ANDROID__
    /* Android's loader exports only the entry points in the NDK API level. */
    PFN_vkCmdPushDescriptorSet vkCmdPushDescriptorSet =
        (PFN_vkCmdPushDescriptorSet)vkGetDeviceProcAddr(dev, "vkCmdPushDescriptorSet");
    PFN_vkCmdBindIndexBuffer2 vkCmdBindIndexBuffer2 =
        (PFN_vkCmdBindIndexBuffer2)vkGetDeviceProcAddr(dev, "vkCmdBindIndexBuffer2");
    PFN_vkCopyImageToMemory vkCopyImageToMemory =
        (PFN_vkCopyImageToMemory)vkGetDeviceProcAddr(dev, "vkCopyImageToMemory");
    CHECK(vkCmdPushDescriptorSet && vkCmdBindIndexBuffer2 && vkCopyImageToMemory);
#endif
    VkQueue queue;
    vkGetDeviceQueue(dev, family, 0, &queue);
    VkCommandPool pool;
    VkCommandPoolCreateInfo pci = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                   .queueFamilyIndex = family};
    VK(vkCreateCommandPool(dev, &pci, NULL, &pool));
    VkCommandBuffer cb;
    VkCommandBufferAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      .commandPool = pool,
                                      .commandBufferCount = 1};
    VK(vkAllocateCommandBuffers(dev, &ai, &cb));

    VkBuffer buf;
    VkBufferCreateInfo bci = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = 4096,
        .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT |
                 VK_BUFFER_USAGE_TRANSFER_DST_BIT | VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT};
    VK(vkCreateBuffer(dev, &bci, NULL, &buf));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(dev, buf, &req);
    VkDeviceMemory mem =
        allocate(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VK(vkBindBufferMemory(dev, buf, mem, 0));
    void *mapped;
    VK(vkMapMemory(dev, mem, 0, 4096, 0, &mapped));
    memset(mapped, 0, 4096);
    VkDrawIndirectCommand draw = {.vertexCount = 3, .instanceCount = 1};
    memcpy((char *)mapped + 128, &draw, sizeof(draw));
    VkDispatchIndirectCommand dispatch = {4, 2, 1};
    VkDrawIndexedIndirectCommand indexed = {.indexCount = 3, .instanceCount = 1};
    const uint16_t indices[] = {0, 1, 2};
    const uint8_t indices8[] = {0, 1, 2};
    memcpy((char *)mapped + 144, &dispatch, sizeof(dispatch));
    memcpy((char *)mapped + 160, &indexed, sizeof(indexed));
    memcpy((char *)mapped + 192, indices, sizeof(indices));
    memcpy((char *)mapped + 208, indices8, sizeof(indices8));

    const VkFormat fmt = VK_FORMAT_R8G8B8A8_UNORM;
    VkImageCreateInfo ici = {.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
                             .imageType = VK_IMAGE_TYPE_2D,
                             .format = fmt,
                             .extent = {16, 16, 1},
                             .mipLevels = 1,
                             .arrayLayers = 1,
                             .samples = VK_SAMPLE_COUNT_1_BIT,
                             .usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT |
                                      VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
                                      (core14 ? VK_IMAGE_USAGE_HOST_TRANSFER_BIT : 0)};
    VkImage img;
    VK(vkCreateImage(dev, &ici, NULL, &img));
    vkGetImageMemoryRequirements(dev, img, &req);
    VkDeviceMemory imem = allocate(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    VK(vkBindImageMemory(dev, img, imem, 0));
    VkImageViewCreateInfo vi = {.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
                                .image = img,
                                .viewType = VK_IMAGE_VIEW_TYPE_2D,
                                .format = fmt,
                                .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
    VkImageView view;
    VK(vkCreateImageView(dev, &vi, NULL, &view));
    VkDescriptorSetLayoutBinding binding = {.binding = 0,
                                            .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
                                            .descriptorCount = 1,
                                            .stageFlags = VK_SHADER_STAGE_COMPUTE_BIT};
    VkDescriptorSetLayoutCreateInfo li = {.sType =
                                              VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
                                          .flags = core14 ? VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT : 0,
                                          .bindingCount = 1,
                                          .pBindings = &binding};
    VkDescriptorSetLayout set_layout;
    VK(vkCreateDescriptorSetLayout(dev, &li, NULL, &set_layout));
    VkDescriptorPool dp = VK_NULL_HANDLE;
    VkDescriptorSet set = VK_NULL_HANDLE;
    if (!core14) {
        VkDescriptorPoolSize size = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
        VkDescriptorPoolCreateInfo dpi = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
                                          .poolSizeCount = 1,
                                          .pPoolSizes = &size,
                                          .maxSets = 1};
        VK(vkCreateDescriptorPool(dev, &dpi, NULL, &dp));
        VkDescriptorSetAllocateInfo da = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
                                          .descriptorPool = dp,
                                          .descriptorSetCount = 1,
                                          .pSetLayouts = &set_layout};
        VK(vkAllocateDescriptorSets(dev, &da, &set));
    }
    VkDescriptorBufferInfo dbi = {buf, 0, 64};
    VkWriteDescriptorSet wr = {.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
                               .dstSet = set,
                               .descriptorCount = 1,
                               .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
                               .pBufferInfo = &dbi};
    if (!core14)
        vkUpdateDescriptorSets(dev, 1, &wr, 0, NULL);
    VkPipelineLayoutCreateInfo pli = {.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
                                      .setLayoutCount = 1,
                                      .pSetLayouts = &set_layout};
    VkPipelineLayout layout;
    VK(vkCreatePipelineLayout(dev, &pli, NULL, &layout));
    VkComputePipelineCreateInfo compute = {
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .layout = layout,
        .stage = stage(VK_SHADER_STAGE_COMPUTE_BIT, comp, sizeof(comp))};
    VkPipeline cp, gp;
    VK(vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &compute, NULL, &cp));
    VkPipelineShaderStageCreateInfo stages[] = {
        stage(VK_SHADER_STAGE_VERTEX_BIT, vert, sizeof(vert)),
        stage(VK_SHADER_STAGE_FRAGMENT_BIT, frag, sizeof(frag))};
    VkPipelineVertexInputStateCreateInfo vin = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
        .topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST};
    VkRect2D area = {{0, 0}, {16, 16}};
    VkViewport vp = {0, 0, 16, 16, 0, 1};
    VkPipelineViewportStateCreateInfo viewport = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount = 1,
        .pViewports = &vp,
        .scissorCount = 1,
        .pScissors = &area};
    VkPipelineRasterizationStateCreateInfo rs = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO, .lineWidth = 1};
    VkPipelineMultisampleStateCreateInfo ms = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
        .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT};
    VkPipelineColorBlendAttachmentState ca = {.colorWriteMask = 15};
    VkPipelineColorBlendStateCreateInfo blend = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
        .attachmentCount = 1,
        .pAttachments = &ca};
    VkPipelineRenderingCreateInfo ri = {.sType = VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO,
                                        .colorAttachmentCount = 1,
                                        .pColorAttachmentFormats = &fmt};
    VkDynamicState state = VK_DYNAMIC_STATE_SCISSOR;
    VkPipelineDynamicStateCreateInfo dynamic = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO,
        .dynamicStateCount = 1,
        .pDynamicStates = &state};
    VkGraphicsPipelineCreateInfo graphics = {.sType =
                                                 VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,
                                             .pNext = &ri,
                                             .stageCount = 2,
                                             .pStages = stages,
                                             .pVertexInputState = &vin,
                                             .pInputAssemblyState = &ia,
                                             .pViewportState = &viewport,
                                             .pRasterizationState = &rs,
                                             .pMultisampleState = &ms,
                                             .pColorBlendState = &blend,
                                             .pDynamicState = &dynamic,
                                             .layout = layout};
    VK(vkCreateGraphicsPipelines(dev, VK_NULL_HANDLE, 1, &graphics, NULL, &gp));
    enum { NSAMPLES = 7, FIRST = 1 };
    VkQueryPool timestamps = VK_NULL_HANDLE;
    if (timed) {
        VkQueryPoolCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO,
                                    .queryType = VK_QUERY_TYPE_TIMESTAMP,
                                    .queryCount = FIRST + NSAMPLES};
        VK(vkCreateQueryPool(dev, &qi, NULL, &timestamps));
    }
    VkCommandBufferBeginInfo bi = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    VK(vkBeginCommandBuffer(cb, &bi));
    if (timed) {
        vkCmdResetQueryPool(cb, timestamps, FIRST, NSAMPLES);
        vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, timestamps, FIRST);
    }
    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, cp);
    if (core14)
        vkCmdPushDescriptorSet(cb, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &wr);
    else
        vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &set, 0, NULL);
    /* Disjoint halves of the result buffer exercise both workgroup paths. */
    vkCmdDispatch(cb, 8, 1, 1);
    vkCmdDispatchIndirect(cb, buf, 144);
    if (timed)
        vkCmdWriteTimestamp2(cb, VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT, timestamps, FIRST + 1);
    VkImageMemoryBarrier barrier = {.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
                                    .dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
                                    .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED,
                                    .newLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
                                    .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                    .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                    .image = img,
                                    .subresourceRange = vi.subresourceRange};
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                         VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, 0, 0, NULL, 0, NULL, 1,
                         &barrier);
    VkRenderingAttachmentInfo attachment = {.sType = VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,
                                            .imageView = view,
                                            .imageLayout = barrier.newLayout,
                                            .loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR,
                                            .storeOp = VK_ATTACHMENT_STORE_OP_STORE};
    VkRenderingInfo render = {.sType = VK_STRUCTURE_TYPE_RENDERING_INFO,
                              .renderArea = area,
                              .layerCount = 1,
                              .colorAttachmentCount = 1,
                              .pColorAttachments = &attachment};
    vkCmdBeginRendering(cb, &render);
    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, gp);
    /* A successful later draw must not hide a missing earlier draw. */
    VkRect2D strip = {{0, 0}, {4, 16}};
    vkCmdSetScissor(cb, 0, 1, &strip);
    if (replay) {
        /* Give each direct draw its own pixel, keeping fragment cost small.
         * Leave the other three strips to the indirect and indexed paths. */
        for (int y = 0; y < 16; ++y) {
            for (int x = 0; x < 4; ++x) {
                VkRect2D pixel = {{x, y}, {1, 1}};
                vkCmdSetScissor(cb, 0, 1, &pixel);
                vkCmdDraw(cb, 3, 1, 0, 0);
            }
        }
    } else {
        vkCmdDraw(cb, 3, 1, 0, 0);
    }
    strip.offset.x = 4;
    vkCmdSetScissor(cb, 0, 1, &strip);
    vkCmdDrawIndirect(cb, buf, 128, 1, sizeof(draw));
    if (timed)
        vkCmdWriteTimestamp2(cb, VK_PIPELINE_STAGE_2_FRAGMENT_SHADER_BIT, timestamps, FIRST + 2);
    if (core14)
        vkCmdBindIndexBuffer2(cb, buf, 208, sizeof(indices8), VK_INDEX_TYPE_UINT8);
    else
        vkCmdBindIndexBuffer(cb, buf, 192, VK_INDEX_TYPE_UINT16);
    strip.offset.x = 8;
    vkCmdSetScissor(cb, 0, 1, &strip);
    vkCmdDrawIndexed(cb, 3, 1, 0, 0, 0);
    strip.offset.x = 12;
    vkCmdSetScissor(cb, 0, 1, &strip);
    vkCmdDrawIndexedIndirect(cb, buf, 160, 1, sizeof(indexed));
    if (timed)
        vkCmdWriteTimestamp2(cb, VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT, timestamps,
                             FIRST + 3);
    if (timed)
        vkCmdWriteTimestamp2(cb, VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT, timestamps,
                             FIRST + 4);
    vkCmdEndRendering(cb);
    if (timed)
        vkCmdWriteTimestamp2(cb, VK_PIPELINE_STAGE_2_ALL_GRAPHICS_BIT, timestamps, FIRST + 5);
    barrier.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    barrier.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    barrier.oldLayout = barrier.newLayout;
    barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
                         VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, NULL, 0, NULL, 1, &barrier);
    VkBufferImageCopy copy = {.bufferOffset = 256,
                              .imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                              .imageExtent = {16, 16, 1}};
    vkCmdCopyImageToBuffer(cb, img, barrier.newLayout, buf, 1, &copy);
    VkQueryResultFlags flags = VK_QUERY_RESULT_WITH_AVAILABILITY_BIT | VK_QUERY_RESULT_WAIT_BIT;
    if (timed) {
        vkCmdWriteTimestamp2(cb, VK_PIPELINE_STAGE_2_BOTTOM_OF_PIPE_BIT, timestamps, FIRST + 6);
        vkCmdCopyQueryPoolResults(cb, timestamps, FIRST, NSAMPLES, buf, 2048, 24,
                                  flags | VK_QUERY_RESULT_64_BIT);
        vkCmdCopyQueryPoolResults(cb, timestamps, FIRST, NSAMPLES, buf, 3072, 12, flags);
    }
    VkMemoryBarrier host = {.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
                            .srcAccessMask =
                                VK_ACCESS_TRANSFER_WRITE_BIT | VK_ACCESS_SHADER_WRITE_BIT,
                            .dstAccessMask = VK_ACCESS_HOST_READ_BIT};
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT,
                         VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &host, 0, NULL, 0, NULL);
    VK(vkEndCommandBuffer(cb));
    /* Replay the same recorded jobs. Each pass must produce fresh output. */
    enum { WARMUP = 32, SAMPLES = 201 };
    uint64_t cpu[SAMPLES], elapsed[SAMPLES], gpu_time[SAMPLES];
    unsigned passes = replay ? WARMUP + SAMPLES : 3;
    for (unsigned pass = 0; !offline && pass < passes; ++pass) {
        memset(mapped, 0, 64);
        memset((char *)mapped + 256, 0, 4096 - 256);
        VkFenceCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        VkFence fence;
        VK(vkCreateFence(dev, &fi, NULL, &fence));
        VkSubmitInfo sub = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                            .commandBufferCount = 1,
                            .pCommandBuffers = &cb};
        uint64_t begin = clock_ns(CLOCK_MONOTONIC);
        uint64_t before = clock_ns(CLOCK_THREAD_CPUTIME_ID);
        VK(vkQueueSubmit(queue, 1, &sub, fence));
        uint64_t after = clock_ns(CLOCK_THREAD_CPUTIME_ID);
        VK(vkWaitForFences(dev, 1, &fence, VK_TRUE, 5000000000ULL));
        uint64_t end = clock_ns(CLOCK_MONOTONIC);
        vkDestroyFence(dev, fence, NULL);
        uint64_t wide[NSAMPLES][2];
        uint32_t narrow[NSAMPLES][2];
        VK(vkGetQueryPoolResults(dev, timestamps, FIRST, NSAMPLES, sizeof(wide), wide,
                                 sizeof(*wide), flags | VK_QUERY_RESULT_64_BIT));
        VK(vkGetQueryPoolResults(dev, timestamps, FIRST, NSAMPLES, sizeof(narrow), narrow,
                                 sizeof(*narrow), flags));
        for (unsigned i = 0; i < NSAMPLES; i++) {
            uint64_t *w = (uint64_t *)mapped + 256 + 3 * i;
            uint32_t *n = (uint32_t *)mapped + 768 + 3 * i;
            CHECK(wide[i][0] && wide[i][1] && narrow[i][1]);
            CHECK(!i || wide[i][0] >= wide[i - 1][0]);
            CHECK(w[0] == wide[i][0] && w[1] && !w[2]);
            CHECK(n[0] == narrow[i][0] && n[1] && !n[2]);
            CHECK(n[0] == (uint32_t)w[0]);
        }
        CHECK(wide[NSAMPLES - 1][0] > wide[0][0]);
        if (pass >= WARMUP) {
            cpu[pass - WARMUP] = after - before;
            elapsed[pass - WARMUP] = end - begin;
            gpu_time[pass - WARMUP] = (wide[NSAMPLES - 1][0] - wide[0][0]) *
                                      (double)props.limits.timestampPeriod;
        }
        if (!pass)
            printf("%u ordered timestamps, host and GPU copies match (%.4f ns/tick)\n",
                   NSAMPLES, props.limits.timestampPeriod);
        for (unsigned i = 0; i < 16; i++)
            CHECK(((uint32_t *)mapped)[i] == 0x90800011u + i);
        for (unsigned i = 0; i < 256; i++)
            CHECK(((uint32_t *)mapped)[64 + i] == 0xff00ff00u);
        if (core14) {
            uint32_t pixels[256] = {0};
            VkImageToMemoryCopy region = {
                .sType = VK_STRUCTURE_TYPE_IMAGE_TO_MEMORY_COPY,
                .pHostPointer = pixels,
                .imageSubresource = copy.imageSubresource,
                .imageExtent = copy.imageExtent};
            VkCopyImageToMemoryInfo info = {
                .sType = VK_STRUCTURE_TYPE_COPY_IMAGE_TO_MEMORY_INFO,
                .srcImage = img,
                .srcImageLayout = barrier.newLayout,
                .regionCount = 1,
                .pRegions = &region};
            VK(vkCopyImageToMemory(dev, &info));
            CHECK(!memcmp(pixels, (uint32_t *)mapped + 64, sizeof(pixels)));
            if (!pass)
                puts("Core 1.4 push descriptors, UINT8 indexed draws and host image copy passed");
        }
    }
    if (replay) {
        printf("67 draws per submission, %u warmups, %u samples\n", WARMUP, SAMPLES);
        report("vkQueueSubmit thread CPU", cpu, SAMPLES);
        report("Submit to fence", elapsed, SAMPLES);
        report("GPU timestamp span", gpu_time, SAMPLES);
    }
    vkDestroyCommandPool(dev, pool, NULL);
    vkDestroyQueryPool(dev, timestamps, NULL);
    vkDestroyPipeline(dev, cp, NULL);
    vkDestroyPipeline(dev, gp, NULL);
    vkDestroyShaderModule(dev, stages[0].module, NULL);
    vkDestroyShaderModule(dev, stages[1].module, NULL);
    vkDestroyShaderModule(dev, compute.stage.module, NULL);
    vkDestroyPipelineLayout(dev, layout, NULL);
    vkDestroyDescriptorPool(dev, dp, NULL);
    vkDestroyDescriptorSetLayout(dev, set_layout, NULL);
    vkDestroyImageView(dev, view, NULL);
    vkDestroyImage(dev, img, NULL);
    vkFreeMemory(dev, imem, NULL);
    vkUnmapMemory(dev, mem);
    vkDestroyBuffer(dev, buf, NULL);
    vkFreeMemory(dev, mem, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroyInstance(instance, NULL);
    puts(offline ? "PanVK recorded both dispatches, four draw paths and a copy (no submission)"
                 : "PanVK compute and pixel readback passed");
    return 0;
}
