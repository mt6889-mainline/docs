/* SPDX-License-Identifier: MIT */
/* Exercise minigbm's Android YV12 layout through the native EGL import path. */
#define EGL_EGLEXT_PROTOTYPES 1
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <android/hardware_buffer.h>
#include <stdio.h>

/* ImageFormat.YV12 is a public Android format without an NDK enum name. */
#define ANDROID_YV12 0x32315659u

static int test_import(EGLDisplay d, unsigned format, unsigned width, unsigned height) {
    const AHardwareBuffer_Desc desc = {
        .width = width,
        .height = height,
        .layers = 1,
        .format = format,
        .usage = AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE | AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN,
    };
    AHardwareBuffer *buffer = NULL;
    int ret = AHardwareBuffer_allocate(&desc, &buffer);
    if (ret) {
        fprintf(stderr, "format %#x %ux%u allocation failed (%d)\n", format, width, height, ret);
        return 1;
    }
    EGLClientBuffer native = eglGetNativeClientBufferANDROID(buffer);
    EGLImageKHR image = native ? eglCreateImageKHR(d, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID,
                                                  native, NULL)
                               : EGL_NO_IMAGE_KHR;
    int failed = image == EGL_NO_IMAGE_KHR || !eglDestroyImageKHR(d, image);
    if (failed)
        fprintf(stderr, "format %#x %ux%u import failed (EGL %#x)\n", format, width, height,
                eglGetError());
    else
        printf("format %#x %ux%u import passed\n", format, width, height);
    AHardwareBuffer_release(buffer);
    return failed;
}

int main(void) {
    EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (!eglInitialize(d, NULL, NULL)) {
        fprintf(stderr, "eglInitialize failed (EGL %#x)\n", eglGetError());
        return 1;
    }
    int failed = test_import(d, AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM, 576, 1024);
    failed |= test_import(d, ANDROID_YV12, 576, 1024);
    failed |= test_import(d, ANDROID_YV12, 1024, 576);
    failed |= test_import(d, AHARDWAREBUFFER_FORMAT_Y8Cb8Cr8_420, 576, 1024);
    return failed || !eglTerminate(d);
}
