# Mesa for Mali-G77 on the Reno5 Pro

This Arch Linux ARM package is named `mesa-G77`. It bundles Panfrost for OpenGL and
PanVK for Vulkan, plus the EGL, GBM and Vulkan loader files they use. The
package targets the CPH2201 with the kernel's DRM Panfrost driver. Droidloom's
[Android graphics libraries](android/README.md) are separate.

## Tested on the phone

| Path | Result |
| --- | --- |
| Panfrost OpenGL | OpenGL 3.1 and OpenGL ES 3.1 rendered and read back pixels on the Mali-G77 MC9 |
| PanVK API | The physical device reported Vulkan 1.4.370 without a version override |
| PanVK commands | Compute, direct and indirect drawing, push descriptors, UINT8 index buffers, host image copy and GPU timestamps passed |
| Wayland presentation | The Vulkan demo presented 60 frames to the running session with the display awake |
| Pacman upgrade | A transaction against a copy of the phone's database replaced the three Denial graphics packages and resolved their dependencies |

PanVK on the G77 is experimental and has no Khronos conformance claim. The local Vulkan 1.4 path suppresses the PanVK startup warning for this GPU.
Fallback and other nonconformant devices still print it. These
checks cover specific commands. Full Vulkan CTS, application compatibility and
system-wide compositor use need separate validation. If the kernel does not
expose the GPU timestamp counter and frequency, the driver reports Vulkan 1.3.
Other hardware requirements for reporting 1.4 include at least eight color
attachments and support for 256 invocations in a compute workgroup.

## Preview without installing

Extract the archive in a writable, executable directory on the phone as your
regular user.

    bsdtar xf mesa-g77-combined-aarch64.tar.zst
    cd mesa-g77-combined
    sha256sum -c SHA256SUMS
    bash preview.sh

The script loads the package into its own test processes and leaves the system
packages and current compositor alone. Each OpenGL test checks a rendered
pixel. The Vulkan test checks 16 compute results, 256 rendered pixels and seven
ordered timestamps with matching GPU and host readbacks. Its physical device
version must be at least 1.4. Stop if a check fails or the kernel reports a GPU
fault, reset or timeout.

## Install and roll back

Save matching copies of the three installed Denial packages before upgrading.
The replacement package is locally built and unsigned. Check the installed
versions and ensure that libdisplay-info provides libdisplay-info.so.4.

    pacman -Q mesa-denial vulkan-panfrost-denial vulkan-mesa-implicit-layers-denial libdisplay-info
    sudo pacman -U ./mesa-G77-*-aarch64.pkg.tar.zst

Pacman prompts to remove the three old packages in the same transaction. If
it reports unexpected file conflicts, stop and investigate. Save your work and
reboot before verifying the new package in the full graphical session. Check
lock, wake, refresh rate changes, Camera and Droidloom, and use
`vulkaninfo --summary` to check that the physical device is using the expected
commit. To roll back, reinstall the three original packages together from a
separate directory and reboot. Keep those packages reachable from a text
console in case the graphical session fails. No partition flash is needed.

The boot-time graphics compatibility service checks both stock library hashes
and skips its host library copies when the installed packages differ.

## Rebuild the package

Use the Mesa checkout at `mesa-stuff/mesa` on branch `mt6889/g77`. The PKGBUILD
pins the exact Git revision, based on `6bdce2d3e53`. The build uses Arch x86_64,
Clang and LLVM 23, lld, libclc, SPIR-V Tools, glslang, libdrm, zlib, Wayland
scanner, Python with PyYAML, uv, pkgconf, bison, flex, makepkg, fakeroot, bsdtar,
curl, zstd and aarch64-linux-gnu-binutils. Run these from the project root.

    docs-mt6889/mesa-g77/prepare.sh
    docs-mt6889/mesa-g77/package.sh
    docs-mt6889/mesa-g77/check.sh

The package lands in `out/mesa-g77-combined`. The last step places
`mesa-g77-combined-aarch64.tar.zst` and its SHA-256 file in `out`. Work files
live in `.work/g77` and `.work/tmp`. Keep pinned dependency archives since
rolling mirrors may retire them. The first step reuses cached archives and
verifies their hashes against `packages.sha256`.

The host shader tools and both phone drivers are built from the same source.
The checks validate AArch64 ELF dependencies and record graphics and compute
commands under QEMU. The no-op DRM shim exercises model selection and the
Vulkan 1.3 fallback. It is excluded from the package.

## Hardware paths

Mesa extracts the model from GPU ID 0x90800011 as `PAN_PROD_ID(9, 0, 0)`. The
shader mask 0x660067 describes nine active cores. The V9 backend uses Valhall
shader descriptors with DRM Job Manager submission. Each JM tiler context has
its own primitive list. The original layer number is passed to fragment
shaders. Timestamp commands request the kernel's GPU cycle counter for the
batch that writes the timestamp and preserve attachments when rendering
continues in the following batch.
