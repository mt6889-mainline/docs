/* SPDX-License-Identifier: MIT */
/* Android PanVK graphics queues. Run with an external timeout to catch deadlocks. */
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <vulkan/vulkan.h>

#define CHECK(x)                                                                                   \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            fprintf(stderr, "%d: %s failed\n", __LINE__, #x);                                      \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)
#define VK(x)                                                                                      \
    do {                                                                                           \
        VkResult result = (x);                                                                     \
        if (result != VK_SUCCESS) {                                                                \
            fprintf(stderr, "%d: %s returned %d\n", __LINE__, #x, result);                         \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)

enum { WORDS = 1024, ROUNDS = 64 };
static const uint64_t timeout = 3000000000ull;
static VkDevice device;
static VkQueue queues[2];
static VkCommandBuffer commands[2];
static uint32_t *data;
static pthread_barrier_t start;

static void check_data(unsigned i) {
    for (unsigned j = 0; j < WORDS; ++j)
        CHECK(data[i * WORDS + j] == 0x77990000u + i);
}

static void *worker(void *arg) {
    unsigned i = *(unsigned *)arg;
    VkSubmitInfo submit = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                           .commandBufferCount = 1,
                           .pCommandBuffers = &commands[i]};
    pthread_barrier_wait(&start);
    for (unsigned n = 0; n < ROUNDS; ++n) {
        data[i * WORDS] = 0;
        VK(vkQueueSubmit(queues[i], 1, &submit, VK_NULL_HANDLE));
        VK(vkQueueWaitIdle(queues[i]));
        check_data(i);
    }
    return NULL;
}

static void test_sync(void) {
    VkSemaphoreTypeCreateInfo type = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO,
                                      .semaphoreType = VK_SEMAPHORE_TYPE_TIMELINE};
    VkSemaphoreCreateInfo si = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore binary, timeline;
    VK(vkCreateSemaphore(device, &si, NULL, &binary));
    si.pNext = &type;
    VK(vkCreateSemaphore(device, &si, NULL, &timeline));
    VkFenceCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VkFence fence;
    VK(vkCreateFence(device, &fi, NULL, &fence));
    VkPipelineStageFlags stage = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
    for (unsigned i = 0; i < 2; ++i) {
        /* This submit has no command buffer. Its fence must stay unsignaled
         * until the other queue advances the timeline to the requested point. */
        VkSemaphoreSubmitInfo point = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_SUBMIT_INFO,
                                       .semaphore = timeline,
                                       .value = i + 1,
                                       .stageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT};
        VkSubmitInfo2 wait = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO_2,
                              .waitSemaphoreInfoCount = 1,
                              .pWaitSemaphoreInfos = &point};
        VK(vkQueueSubmit2(queues[i], 1, &wait, fence));
        CHECK(vkWaitForFences(device, 1, &fence, VK_TRUE, 1000000) == VK_TIMEOUT);
        VkCommandBufferSubmitInfo cmd = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_SUBMIT_INFO,
                                         .commandBuffer = commands[1 - i]};
        VkSubmitInfo2 signal = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO_2,
                                .commandBufferInfoCount = 1,
                                .pCommandBufferInfos = &cmd,
                                .signalSemaphoreInfoCount = 1,
                                .pSignalSemaphoreInfos = &point};
        VK(vkQueueSubmit2(queues[1 - i], 1, &signal, VK_NULL_HANDLE));
        VK(vkWaitForFences(device, 1, &fence, VK_TRUE, timeout));
        check_data(1 - i);
        VK(vkResetFences(device, 1, &fence));

        data[i * WORDS] = 0;
        VkSubmitInfo send = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                             .commandBufferCount = 1,
                             .pCommandBuffers = &commands[i],
                             .signalSemaphoreCount = 1,
                             .pSignalSemaphores = &binary};
        VkSubmitInfo receive = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                                .waitSemaphoreCount = 1,
                                .pWaitSemaphores = &binary,
                                .pWaitDstStageMask = &stage};
        VK(vkQueueSubmit(queues[i], 1, &send, VK_NULL_HANDLE));
        VK(vkQueueSubmit(queues[1 - i], 1, &receive, fence));
        VK(vkWaitForFences(device, 1, &fence, VK_TRUE, timeout));
        check_data(i);
        VK(vkResetFences(device, 1, &fence));
    }
    VK(vkDeviceWaitIdle(device));
    vkDestroyFence(device, fence, NULL);
    vkDestroySemaphore(device, timeline, NULL);
    vkDestroySemaphore(device, binary, NULL);
    puts("PASS: bidirectional timeline waits, empty submits, binary semaphores and fences");
}

int main(void) {
    setbuf(stdout, NULL);
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
                             .apiVersion = VK_API_VERSION_1_3};
    VkInstanceCreateInfo ii = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                               .pApplicationInfo = &app};
    VkInstance instance;
    VK(vkCreateInstance(&ii, NULL, &instance));
    VkPhysicalDevice gpus[8];
    uint32_t count = 8;
    VK(vkEnumeratePhysicalDevices(instance, &count, gpus));
    CHECK(count);
    VkPhysicalDevice gpu = gpus[0];
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    VkQueueFamilyProperties families[16];
    VkQueueFamilyProperties2 families2[16] = {0};
    for (unsigned i = 0; i < 16; ++i)
        families2[i].sType = VK_STRUCTURE_TYPE_QUEUE_FAMILY_PROPERTIES_2;
    count = 16;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, families);
    uint32_t count2 = 16;
    vkGetPhysicalDeviceQueueFamilyProperties2(gpu, &count2, families2);
    CHECK(count == count2);
    unsigned family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_GRAPHICS_BIT))
        ++family;
    CHECK(family < count);
    printf("%s graphics family %u: queues %u / %u\n", props.deviceName, family,
           families[family].queueCount, families2[family].queueFamilyProperties.queueCount);
    CHECK(families[family].queueCount == families2[family].queueFamilyProperties.queueCount);
    CHECK(families[family].queueCount >= 2);
    float priorities[] = {1.0f, 0.0f};
    VkDeviceQueueCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                  .queueFamilyIndex = family,
                                  .queueCount = 2,
                                  .pQueuePriorities = priorities};
    VkPhysicalDeviceTimelineSemaphoreFeatures timeline = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_TIMELINE_SEMAPHORE_FEATURES,
        .timelineSemaphore = VK_TRUE};
    VkPhysicalDeviceSynchronization2Features sync = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SYNCHRONIZATION_2_FEATURES,
        .pNext = &timeline,
        .synchronization2 = VK_TRUE};
    VkDeviceCreateInfo di = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                             .pNext = &sync,
                             .queueCreateInfoCount = 1,
                             .pQueueCreateInfos = &qi};
    VK(vkCreateDevice(gpu, &di, NULL, &device));
    for (unsigned i = 0; i < 2; ++i) {
        vkGetDeviceQueue(device, family, i, &queues[i]);
        VkDeviceQueueInfo2 info = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_INFO_2,
                                   .queueFamilyIndex = family,
                                   .queueIndex = i};
        VkQueue handle;
        vkGetDeviceQueue2(device, &info, &handle);
        CHECK(handle && handle == queues[i]);
    }
    CHECK(queues[0] != queues[1]);
    VkCommandPoolCreateInfo pool_info = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                         .queueFamilyIndex = family};
    VkCommandPool pool;
    VK(vkCreateCommandPool(device, &pool_info, NULL, &pool));
    VkCommandBufferAllocateInfo ca = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      .commandPool = pool,
                                      .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
                                      .commandBufferCount = 2};
    VK(vkAllocateCommandBuffers(device, &ca, commands));
    VkBufferCreateInfo bi = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                             .size = 2 * WORDS * sizeof(*data),
                             .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT};
    VkBuffer buffer;
    VK(vkCreateBuffer(device, &bi, NULL, &buffer));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(device, buffer, &req);
    VkPhysicalDeviceMemoryProperties mem;
    vkGetPhysicalDeviceMemoryProperties(gpu, &mem);
    VkMemoryPropertyFlags flags =
        VK_MEMORY_PROPERTY_HOST_COHERENT_BIT | VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT;
    uint32_t idx = 0;
    while (idx < mem.memoryTypeCount && (!(req.memoryTypeBits & (1u << idx)) ||
                                         (mem.memoryTypes[idx].propertyFlags & flags) != flags))
        ++idx;
    CHECK(idx < mem.memoryTypeCount);
    VkMemoryAllocateInfo alloc = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                  .allocationSize = req.size,
                                  .memoryTypeIndex = idx};
    VkDeviceMemory memory;
    VK(vkAllocateMemory(device, &alloc, NULL, &memory));
    VK(vkBindBufferMemory(device, buffer, memory, 0));
    VK(vkMapMemory(device, memory, 0, VK_WHOLE_SIZE, 0, (void **)&data));
    for (unsigned i = 0; i < 2; ++i) {
        data[i * WORDS] = 0;
        VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        VK(vkBeginCommandBuffer(commands[i], &begin));
        vkCmdFillBuffer(commands[i], buffer, i * WORDS * sizeof(*data), WORDS * sizeof(*data),
                        0x77990000u + i);
        VkMemoryBarrier host = {.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
                                .srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
                                .dstAccessMask = VK_ACCESS_HOST_READ_BIT};
        vkCmdPipelineBarrier(commands[i], VK_PIPELINE_STAGE_TRANSFER_BIT,
                             VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &host, 0, NULL, 0, NULL);
        VK(vkEndCommandBuffer(commands[i]));
    }
    test_sync();
    pthread_t threads[2];
    unsigned ids[] = {0, 1};
    CHECK(!pthread_barrier_init(&start, NULL, 2));
    for (unsigned i = 0; i < 2; ++i)
        CHECK(!pthread_create(&threads[i], NULL, worker, &ids[i]));
    for (unsigned i = 0; i < 2; ++i)
        CHECK(!pthread_join(threads[i], NULL));
    pthread_barrier_destroy(&start);
    VK(vkDeviceWaitIdle(device));
    printf("PASS: %d concurrent submissions with queue idle and readback\n", 2 * ROUNDS);
    vkUnmapMemory(device, memory);
    vkDestroyCommandPool(device, pool, NULL);
    vkDestroyBuffer(device, buffer, NULL);
    vkFreeMemory(device, memory, NULL);
    vkDestroyDevice(device, NULL);
    vkDestroyInstance(instance, NULL);
    return 0;
}
