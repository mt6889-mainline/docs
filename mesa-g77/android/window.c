/* SPDX-License-Identifier: MIT */
/* Exercise the Android loader, native swapchain and minigbm row pitch
 * without accessing a user's display. The reader consumes our own frames.
 */
#define VK_USE_PLATFORM_ANDROID_KHR
#include <EGL/egl.h>
#include <GLES3/gl3.h>
#include <android/hardware_buffer.h>
#include <android/native_window.h>
#include <media/NdkImageReader.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <vulkan/vulkan.h>

#define CHECK(expr)                                                                                \
    do {                                                                                           \
        if (!(expr)) {                                                                             \
            fprintf(stderr, "line %d: %s failed\n", __LINE__, #expr);                              \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)
#define OK(expr)                                                                                   \
    do {                                                                                           \
        int res = (expr);                                                                          \
        if (res) {                                                                                 \
            fprintf(stderr, "line %d: %s returned %d\n", __LINE__, #expr, res);                    \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)

enum { W = 253, H = 151, FRAMES = 24 };
static AImageReader *reader;
static ANativeWindow *window;

static void check_frame(unsigned frame) {
    AImage *image = NULL;
    for (int i = 0; i < 200; i++) {
        media_status_t st = AImageReader_acquireNextImage(reader, &image);
        if (st == AMEDIA_OK)
            break;
        CHECK(st == AMEDIA_IMGREADER_NO_BUFFER_AVAILABLE);
        usleep(5000);
    }
    CHECK(image);
    int32_t stride, pixel;
    uint8_t *data;
    int len;
    OK(AImage_getPlaneRowStride(image, 0, &stride));
    OK(AImage_getPlanePixelStride(image, 0, &pixel));
    OK(AImage_getPlaneData(image, 0, &data, &len));
    CHECK(stride >= W * 4 && pixel == 4 && len >= (H - 1) * stride + W * 4);
    if (!frame)
        printf("Image %dx%d, byte stride %d\n", W, H, stride);
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            const uint8_t *p = data + y * stride + 4 * x;
            if (p[frame % 3] != 255 || p[(frame + 1) % 3] || p[(frame + 2) % 3] || p[3] != 255) {
                fprintf(stderr, "frame %u at %d,%d got %u %u %u %u\n", frame, x, y, p[0], p[1],
                        p[2], p[3]);
                exit(1);
            }
        }
    }
    AImage_delete(image);
}

static void egl_test(void) {
    EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    CHECK(eglInitialize(d, NULL, NULL));
    EGLConfig config;
    EGLint count;
    EGLint attrs[] = {EGL_SURFACE_TYPE,
                      EGL_WINDOW_BIT,
                      EGL_RENDERABLE_TYPE,
                      EGL_OPENGL_ES3_BIT,
                      EGL_RED_SIZE,
                      8,
                      EGL_GREEN_SIZE,
                      8,
                      EGL_BLUE_SIZE,
                      8,
                      EGL_ALPHA_SIZE,
                      8,
                      EGL_NONE};
    EGLint ver[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    CHECK(eglChooseConfig(d, attrs, &config, 1, &count) && count);
    EGLContext ctx = eglCreateContext(d, config, EGL_NO_CONTEXT, ver);
    EGLSurface s = eglCreateWindowSurface(d, config, window, NULL);
    CHECK(ctx && s && eglMakeCurrent(d, s, s, ctx));
    printf("%s %s\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));
    CHECK(strstr((const char *)glGetString(GL_RENDERER), "Mali-G77"));
    for (unsigned f = 0; f < FRAMES; f++) {
        glClearColor(f % 3 == 0, f % 3 == 1, f % 3 == 2, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        CHECK(glGetError() == GL_NO_ERROR && eglSwapBuffers(d, s));
        check_frame(f);
    }
    eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroySurface(d, s);
    eglDestroyContext(d, ctx);
    eglTerminate(d);
}

static void vk_test(unsigned queue_count) {
    const char *iext[] = {"VK_KHR_surface", "VK_KHR_android_surface"};
    const char *dext[] = {"VK_KHR_swapchain"};
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
                             .apiVersion = VK_API_VERSION_1_1};
    VkInstanceCreateInfo ii = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                               .pApplicationInfo = &app,
                               .enabledExtensionCount = 2,
                               .ppEnabledExtensionNames = iext};
    VkInstance inst;
    OK(vkCreateInstance(&ii, NULL, &inst));
    VkAndroidSurfaceCreateInfoKHR si = {.sType = VK_STRUCTURE_TYPE_ANDROID_SURFACE_CREATE_INFO_KHR,
                                        .window = window};
    VkSurfaceKHR surf;
    OK(vkCreateAndroidSurfaceKHR(inst, &si, NULL, &surf));
    VkPhysicalDevice gpus[8];
    uint32_t n = 8;
    OK(vkEnumeratePhysicalDevices(inst, &n, gpus));
    CHECK(n);
    VkPhysicalDevice gpu = gpus[0];
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    printf("GPU %s\n", props.deviceName);
    CHECK(props.deviceID == 0x90800011);
    VkBool32 yes;
    OK(vkGetPhysicalDeviceSurfaceSupportKHR(gpu, 0, surf, &yes));
    CHECK(yes);
    VkSurfaceCapabilitiesKHR caps;
    OK(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(gpu, surf, &caps));
    CHECK(caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_DST_BIT);
    VkQueueFamilyProperties family;
    n = 1;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, &family);
    CHECK(n && family.queueCount >= queue_count);
    float priorities[2] = {1, 0};
    VkDeviceQueueCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                  .queueCount = queue_count,
                                  .pQueuePriorities = priorities};
    VkDeviceCreateInfo di = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                             .queueCreateInfoCount = 1,
                             .pQueueCreateInfos = &qi,
                             .enabledExtensionCount = 1,
                             .ppEnabledExtensionNames = dext};
    VkDevice dev;
    OK(vkCreateDevice(gpu, &di, NULL, &dev));
    VkQueue queues[2];
    for (unsigned i = 0; i < queue_count; ++i)
        vkGetDeviceQueue(dev, 0, i, &queues[i]);
    VkSwapchainCreateInfoKHR sc = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = surf,
        .minImageCount = caps.minImageCount,
        .imageFormat = VK_FORMAT_R8G8B8A8_UNORM,
        .imageColorSpace = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,
        .imageExtent = {W, H},
        .imageArrayLayers = 1,
        .imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
        .preTransform = caps.currentTransform,
        .compositeAlpha = caps.supportedCompositeAlpha & -caps.supportedCompositeAlpha,
        .presentMode = VK_PRESENT_MODE_FIFO_KHR,
        .clipped = VK_TRUE};
    VkSwapchainKHR swap;
    OK(vkCreateSwapchainKHR(dev, &sc, NULL, &swap));
    VkImage images[16];
    n = 16;
    OK(vkGetSwapchainImagesKHR(dev, swap, &n, images));
    printf("%u swapchain images\n", n);
    VkSemaphore ready[16];
    VkSemaphoreCreateInfo sem = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    for (unsigned i = 0; i < n; ++i)
        OK(vkCreateSemaphore(dev, &sem, NULL, &ready[i]));
    VkCommandPoolCreateInfo pi = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                  .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT};
    VkCommandPool pool;
    OK(vkCreateCommandPool(dev, &pi, NULL, &pool));
    VkCommandBufferAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      .commandPool = pool,
                                      .commandBufferCount = 1};
    VkCommandBuffer cb;
    OK(vkAllocateCommandBuffers(dev, &ai, &cb));
    VkFenceCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VkFence fence;
    OK(vkCreateFence(dev, &fi, NULL, &fence));
    for (unsigned f = 0; f < FRAMES; f++) {
        uint32_t idx;
        OK(vkAcquireNextImageKHR(dev, swap, 2000000000ULL, VK_NULL_HANDLE, fence, &idx));
        OK(vkWaitForFences(dev, 1, &fence, VK_TRUE, 2000000000ULL));
        OK(vkResetFences(dev, 1, &fence));
        VkCommandBufferBeginInfo bi = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        OK(vkBeginCommandBuffer(cb, &bi));
        VkImageMemoryBarrier b = {.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
                                  .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED,
                                  .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                                  .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
                                  .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                  .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                  .image = images[idx],
                                  .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0, 0, NULL, 0, NULL, 1, &b);
        VkClearColorValue color = {.float32 = {f % 3 == 0, f % 3 == 1, f % 3 == 2, 1}};
        vkCmdClearColorImage(cb, b.image, b.newLayout, &color, 1, &b.subresourceRange);
        b.oldLayout = b.newLayout;
        b.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
        b.srcAccessMask = b.dstAccessMask;
        b.dstAccessMask = 0;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, NULL, 0, NULL, 1, &b);
        OK(vkEndCommandBuffer(cb));
        VkSubmitInfo sub = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                            .commandBufferCount = 1,
                            .pCommandBuffers = &cb,
                            .signalSemaphoreCount = 1,
                            .pSignalSemaphores = &ready[idx]};
        VkQueue render = queues[f % queue_count];
        VkQueue display = queues[(f + 1) % queue_count];
        OK(vkQueueSubmit(render, 1, &sub, VK_NULL_HANDLE));
        VkPresentInfoKHR present = {.sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
                                    .waitSemaphoreCount = 1,
                                    .pWaitSemaphores = &ready[idx],
                                    .swapchainCount = 1,
                                    .pSwapchains = &swap,
                                    .pImageIndices = &idx};
        OK(vkQueuePresentKHR(display, &present));
        /* The Android consumer must observe the release fence on its own. */
        check_frame(f);
        OK(vkQueueWaitIdle(render));
    }
    OK(vkDeviceWaitIdle(dev));
    for (unsigned i = 0; i < n; ++i)
        vkDestroySemaphore(dev, ready[i], NULL);
    vkDestroyFence(dev, fence, NULL);
    vkDestroyCommandPool(dev, pool, NULL);
    vkDestroySwapchainKHR(dev, swap, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroySurfaceKHR(inst, surf, NULL);
    vkDestroyInstance(inst, NULL);
}

int main(int argc, char **argv) {
    setbuf(stdout, NULL);
    CHECK(argc == 2);
    OK(AImageReader_newWithUsage(W, H, AIMAGE_FORMAT_RGBA_8888,
                                 AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN, 3, &reader));
    OK(AImageReader_getWindow(reader, &window));
    if (!strcmp(argv[1], "egl"))
        egl_test();
    else if (!strcmp(argv[1], "vk"))
        vk_test(1);
    else if (!strcmp(argv[1], "vk2"))
        vk_test(2);
    else
        return 2;
    AImageReader_delete(reader);
    printf("%s presented %d frames, every pixel verified\n", argv[1], FRAMES);
    return 0;
}
