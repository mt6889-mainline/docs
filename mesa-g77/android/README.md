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

    sudo pacman -U ./mesa-G77-droidloom-*-aarch64.pkg.tar.zst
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

The initial test used a temporary override and a CPU quota of 175% over
20 ms periods. Its effect on frame rate is unknown. The packaged setup
uses no CPU quota. After reboot, the five mounted libraries matched the
package byte for byte and Android passed the offscreen checks again.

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
