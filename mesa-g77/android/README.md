# Native Droidloom drivers for the Reno5 Pro

The Android build uses the `mt6889/g77-android` branch of the Mesa fork. It targets
Android's ARM64 loader and the Linux Panfrost render node. The host keeps
its own Arch Linux ARM package, `mesa-G77`. The two builds share the fix for
replaying Valhall v9 vertex jobs.

## Build

Prepare the host compiler tools as described in the [host build](../README.md).
With the Mesa checkout at the revision in [revision](revision), run
`docs-mt6889/mesa-g77/android/build.sh` from the project root. The script expects the Android NDK r29 under
/opt/android-sdk/ndk/29.0.14206865 unless ANDROID_NDK_ROOT overrides it.
It checks the pinned libdrm archive, links it statically and verifies the HAL
symbol and ELF dependencies. Outputs live under .work/g77/droidloom in
stage/usr/local/lib and tests. The build leaves the phone unchanged.

## Install or remove the Android drivers

Build the separate Arch Linux ARM package from the project root with
`docs-mt6889/mesa-g77/android/package.sh`. It runs the build and writes a
local unsigned package under `out/mesa-g77-droidloom`. Copy the package to
the phone, save your Android work and run the following in that directory.

    sudo pacman -U ./mesa-G77-droidloom-27.0.0_devel.20261228.3.gaabb0eefa2-1-aarch64.pkg.tar.zst
    sudo systemctl daemon-reload
    sudo systemctl restart droidloomd.service
    droidloomctl wait
    systemctl is-active mesa-g77-droidloom.service
    sudo test -s /run/mesa-g77-droidloom/cell.json

The service prepares its files under `/run` on each start. It checks the
board, graphics backend, vendor image layout and HAL property first. If
the layout changes, inspect `journalctl -u mesa-g77-droidloom.service`.
The optional mount leaves the installed configuration in use if the
generated file is absent. Check `getprop ro.hardware.vulkan` and
`cmd gpu vkjson` in Android for `panfrost` and the G77 device. The host's
`vulkaninfo` checks a different loader.

To revert, remove only `mesa-G77-droidloom` with pacman and reboot. The
original Droidloom files, vendor image and host package stay in place.

## Files used by the Android cell

The systemd override mounts a copy of the Droidloom cell configuration
over /etc/droidloom/cell.json for droidloomd. These paths apply inside Android.

| Android path | Input |
| --- | --- |
| /vendor/build.prop | Copy of the installed override with ro.hardware.vulkan changed from freedreno to panfrost |
| /vendor/lib64/hw | Unchanged mapper.minigbm.so from the vendor image alongside libvulkan_panfrost.so renamed to vulkan.panfrost.so |
| /vendor/lib64/libgallium_dri.so | Android Panfrost build |
| The three existing EGL and GLES override targets | libEGL_mesa.so, libGLESv1_CM_mesa.so and libGLESv2_mesa.so from the same build |

## Android video and graphics checks

The package pinned to `aabb0eefa2` includes the YV12 import fix in
`f57c1bf0851`. Minigbm gives Android YV12 a private format code. The EGL
importer now uses the DRM YVU420 format with the supplied plane metadata.
Before the fix, importing the video buffer could abort SurfaceFlinger.
The owner confirmed playback recovered. This verifies presentation of
decoded frames. Hardware video decoding and encoding need separate tests.

Use the test binaries in `.work/g77/droidloom/tests`. Copy them to a private
test directory in Android and run the following from an Android shell there.
The allocator selection applies only to the test process. Without it the
shell mapper failed before pixel comparison on this system.

    env vendor.minigbm.allocator=dma_heap_images ./yvtest
    env vendor.minigbm.allocator=dma_heap_images ./gltest
    env vendor.minigbm.allocator=dma_heap_images ./vktest --replay
    env vendor.minigbm.allocator=dma_heap_images ./window egl
    env vendor.minigbm.allocator=dma_heap_images ./window vk
    env vendor.minigbm.allocator=dma_heap_images ./window vk2
    env vendor.minigbm.allocator=dma_heap_images timeout 18 ./queues

All five libraries matched the installed Arch package after restarting Droidloom.
The tests passed YV12 imports at 576×1024 and 1024×576, RGBA and flexible
YUV imports, GLES 3.1 readback, PanVK compute, repeated indexed draws,
timestamps and host image copies. Each native window test compared every
pixel in 24 synthetic frames. PanVK reported Vulkan 1.4.370 on Mali-G77 MC9.
This is a local driver test with no claim of Khronos conformance.

The command replay test uses 67 draws per submission, 32 warmups and 201
samples. On the same A77, the median of five submission CPU medians went
from 130.8 to 118.2 microseconds. The owner's earlier Wild Life run scored
1,988 at 11.91 fps on `ca9b995ef7`. There is no new Wild Life score.

## Android graphics queues

Android HWUI uses one graphics queue for drawing and another for uploads.
The earlier G77 driver exposed one queue. Droidloom selected OpenGL and
forcing Skia Vulkan triggered an assertion during initialization.

The Android G77 build now exposes two logical graphics queues. Each has
its own pending submissions. Mesa serializes ready work on the same Job
Manager stream so both queues share a fence chain and the tiler heap.
Submissions without GPU jobs merge their wait fences before signaling.
This change does not add a hardware engine or enable separate priorities.

Leave `droidloomctl renderer automatic` selected. After a fresh Droidloom
start, check `droidloomctl renderer` on the host. It should report Vulkan
in automatic mode. In an Android shell, check a newly started app with

    cmd gpu vkjson | grep queueCount
    getprop ro.hwui.use_vulkan
    getprop debug.hwui.renderer
    dumpsys gfxinfo org.telegram.messenger | grep '^Pipeline='

On the Reno the count was 2, the read-only property was true and the debug
override was empty. Telegram reported `Pipeline=Skia (Vulkan)`. The owner
confirmed smooth scrolling with the trial driver and again after rebooting
release 11 with the installed package. The synthetic UI test sustained 90
draw callbacks per second after warmup on a 90 Hz display. This measures
callbacks inside the app.

Ten runs of `queues` checked both property queries, distinct handles,
bidirectional timeline and binary semaphore handoffs, empty submissions
and 1,280 threaded GPU writes with queue idle and readback. The `vk2`
window test alternated rendering and presentation between queues and
checked all 24 frames through Android's image reader. To isolate a UI
regression, run `droidloomctl renderer opengl` and restart the affected app.
Return to automatic mode when finished.

## Telegram frame timing

The CPU scheduling comparison below predates the two-queue build and
used Skia OpenGL.

With a 90 Hz display and playback stopped, scroll the Telegram Settings
list vertically. Compare the intervals between consecutive valid
`IntendedVsync` entries in `dumpsys gfxinfo org.telegram.messenger framestats`
with Droidloom's clock audit. App timings and the count of frames delivered
to the host measure different stages. Idle gaps are expected.

| Observation | Before the CPU map | With the CPU map |
| --- | --- | --- |
| Median time issuing draw commands in a Settings scroll | 13.85 ms | 6.67 ms |
| Full one-second clock audit intervals in a Settings scroll | 53–64 frames | 72–86 frames |

A longer repeat delivered 73–90 frames per second. The owner confirmed
smooth scrolling. No CPU pinning, frequency floor change or video playback
was needed. Rates vary with content and temperature. See the [CPU map
check](../../validation.md#watch-cpu-activity-on-phonewave).
