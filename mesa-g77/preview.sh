#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Exercise the package payload without changing the running compositor.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
[[ $(uname -m) == aarch64 && $EUID != 0 ]] || {
    echo 'Run as your unprivileged account on the phone.' >&2
    exit 1
}
sha256sum -c SHA256SUMS
stage=$(mktemp -d "$PWD/.preview.XXXXXXXX")
trap 'rm -r -- "$stage"' EXIT
mapfile -t packages < <(awk '$2 ~ /-aarch64[.]pkg[.]tar[.]zst$/ {print $2}' SHA256SUMS)
[[ ${#packages[@]} == 1 && ${packages[0]} == @PKGNAME@-@VERSION@-aarch64.pkg.tar.zst ]]
bsdtar xf "${packages[0]}" -C "$stage" usr
lib=$stage/usr/lib
export LD_LIBRARY_PATH=$lib LIBGL_DRIVERS_PATH=$lib/dri GBM_BACKENDS_PATH=$lib/gbm
export __EGL_VENDOR_LIBRARY_FILENAMES=$stage/usr/share/glvnd/egl_vendor.d/50_mesa.json
export VK_DRIVER_FILES=$stage/usr/share/vulkan/icd.d/panfrost_icd.json
export XDG_DATA_DIRS=$stage/usr/share MESA_SHADER_CACHE_DISABLE=true
unset PAN_GPU_ID LD_PRELOAD LIBGL_ALWAYS_SOFTWARE MESA_LOADER_DRIVER_OVERRIDE
unset MESA_VK_VERSION_OVERRIDE PAN_I_WANT_A_BROKEN_VULKAN_DRIVER
for test in gl gles vulkan; do
    timeout 30 "./checks/$test" | tee "$stage/$test.log"
    grep -Fq 'git-@SHA@' "$stage/$test.log"
done
