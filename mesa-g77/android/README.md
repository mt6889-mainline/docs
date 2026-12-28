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

## Test setup on December 28, 2026

A temporary systemd override mounted a copy of the Droidloom cell configuration
from /run over /etc/droidloom/cell.json for droidloomd. The following paths
were projected inside Android only.

| Android path | Input |
| --- | --- |
| /vendor/build.prop | Copy of the installed override with ro.hardware.vulkan changed from freedreno to panfrost |
| /vendor/lib64/hw | Unchanged mapper.minigbm.so from the vendor image alongside libvulkan_panfrost.so renamed to vulkan.panfrost.so |
| /vendor/lib64/libgallium_dri.so | Android Panfrost build |
| The three existing EGL and GLES override targets | libEGL_mesa.so, libGLESv1_CM_mesa.so and libGLESv2_mesa.so from the same build |

Rebooting clears this setup. Check the contents of the hardware directory
before reusing the test on another vendor image. Projecting a directory hides
any other modules installed there. Keep the original image and configuration
intact. A separate runtime CPU limit of 175% over 20 ms periods was active
for stall diagnosis. Its effect on frame rate is unknown.

## Results with ca9b995ef7

- Android's `cmd gpu vkjson` identified the Mali-G77 MC9 and PanVK 1.4.370.
  The running Vulkan and Gallium library hashes matched the staged build.
- `gltest` passed GLES 3.1 pixel readback. `vktest` passed compute, indexed draws,
  repeated command submission, timestamp checks and pixel readback.
- The owner completed 3DMark Wild Life and reported 1,988 points at 11.91 fps.
  This is a single baseline, with no claim of Vulkan conformance.
- Both `window egl` and `window vk` failed in the Android shell when the mapper could not
  initialize and import an ImageReader buffer. These tests did not reach
  pixel comparison. App presentation and the shell test use different paths.
- CPU stalls remain under investigation. The benchmark ran on kernel build
  43, which predates the fragmented scanout import check in a7470dd91.
