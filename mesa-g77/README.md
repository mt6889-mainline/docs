# Mali-G77 on the Reno5 Pro

This is a local Arch Linux ARM package set for the CPH2201 running Phonewave.
It uses the kernel's DRM Panfrost driver. The two Mesa drivers share a model
entry for MT6889. Android's separate Gallium library is unchanged.

## What has been checked

The ARM64 binaries in the pacman packages were loaded with QEMU and Mesa's
no-op DRM test device. It reports the phone's measured product ID 0x9080,
revision 0x0011 and shader mask 0x660067. That gives nine cores with gaps
in the core IDs. The shim is a build tool and is excluded from the packages.

| Path | Verified offline | Still requires the phone |
| --- | --- | --- |
| Model | Mali-G77 MC9, tilebuffer sizes, G57 and G68 regression checks | Read the live kernel properties with this build |
| Panfrost | Desktop OpenGL 3.1 and OpenGL ES 3.1 contexts, shader linking and draw recording | Read the rendered pixels and test the compositor |
| PanVK | Vulkan 1.3, graphics and compute pipeline compilation, direct and indirect dispatch, indexed and non-indexed draws, and image copy recording | Execute jobs, check pixels and compute output, test presentation and suspend |

A separate PanVK build with assertions enabled also passed command recording.
PanVK emits a non-conformance warning. The ICD manifest lists the instance API
version. Use the physical device's apiVersion to check support. The previous
Phonewave build ran the desktop on this phone with a compatibility copy of
Mesa. Those results do not validate the new packages.

## Check before installing

The archive contains the three packages, SHA256SUMS, preview.sh and three
small ARM64 checks. Extract it to a writable, executable directory on the
phone using a normal user account.

    bsdtar xf mesa-g77-aarch64.tar.zst
    cd mesa-g77
    sha256sum -c SHA256SUMS
    bash preview.sh

This extracts the packages to a private directory for the test processes only.
The preview uses the real GPU, without a display mode switch or a system-wide
install. Each GL test checks a green pixel. The Vulkan test checks 16 compute
results and all 256 pixels in a 16 by 16 color attachment. Each of the four
draw paths writes its own strip. Stop if any test
fails or if the kernel reports a GPU fault, reset or timeout.

## Install and roll back

Save a matching set of the previous packages first. Make sure the installed
libdisplay-info provides libdisplay-info.so.4. These local packages are unsigned.
Use one transaction from the extracted directory, then reboot after saving work.

    pacman -Q mesa-denial vulkan-panfrost-denial vulkan-mesa-implicit-layers-denial libdisplay-info
    sudo pacman -U ./*.pkg.tar.zst

After reboot, check the lock screen, wake from sleep, refresh rate changes,
Camera and Droidloom. Verify the reported driver with vulkaninfo --summary.
If needed, install the three saved packages together from their separate
directory with pacman -U and reboot. Keep the old packages accessible from
a text console in case the graphical session fails. Do not force dependency
or file conflicts. The upgrade changes userspace files only. It needs no
partition flashes.

The boot-time compatibility service checks both stock library hashes. It skips
its host copies when the packages differ. An existing session can still have
the old copies loaded until reboot. The Android runtime has its own check.

## Build and reproduce the checks

Use the Mesa checkout at mesa-stuff/mesa on branch mt6889/g77. The PKGBUILD
pins its Git revision. The source base is 6bdce2d3e53. The build uses Arch
x86_64, Clang and LLVM 23, lld, libclc, SPIR-V Tools, glslang, libdrm, zlib,
Wayland scanner, Python with PyYAML, uv, pkgconf, bison, flex, makepkg,
fakeroot, bsdtar, curl, zstd and aarch64-linux-gnu-binutils. From the project
root run

    docs-mt6889/mesa-g77/prepare.sh
    docs-mt6889/mesa-g77/package.sh
    docs-mt6889/mesa-g77/check.sh

The scripts use .work/g77, .work/tmp and out/mesa-g77. The final check writes
out/mesa-g77-aarch64.tar.zst and its SHA-256 file. The first step reuses
cached archives where possible and verifies each package against packages.sha256.
Rolling mirrors may retire the pinned files. Retain the archives for rebuilds.
The host shader tools and both phone drivers are built from the same source.
The host package database cannot check cross dependencies, so check.sh verifies
AArch64 dependency names against the staging tree and sysroot and runs the ARM
loaders. Pacman still checks the live dependencies during installation.

## Port details

Mesa extracts architecture major, architecture minor and product major from
0x90800011, skipping the revision nibble. This gives PAN_PROD_ID(9, 0, 0).
The device uses Valhall shader descriptors with Job Manager submission. The
v9 backend was adapted from the Phonewave patch by Doctor Logix at 23f5eb2,
including indirect draw helpers and per-layer rendering. This revision uses
the hardware vertex shader state and the current push descriptor API. Each JM
tiler context has its own primitive list. Fragment shaders still receive the
original layer number. The port uses the DRM path without the Android kbase
backend or experimental submission toggles.
