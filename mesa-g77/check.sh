#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Cross-check the package payload with the actual AArch64 loaders.
set -euo pipefail
ulimit -c 0
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../..")
g=$root/.work/g77
m=$root/mesa-stuff/mesa
out=$root/out/mesa-g77-combined
export TMPDIR=$root/.work/tmp TMP=$root/.work/tmp TEMP=$root/.work/tmp
export XDG_CACHE_HOME=$g/cache XDG_RUNTIME_DIR=$g/runtime XDG_CONFIG_HOME=$g/runtime
export XDG_DATA_HOME=$g/runtime MESA_SHADER_CACHE_DISABLE=true
mkdir -p "$TMPDIR" "$out/checks" "$g/checks"
mkdir -m 700 -p "$g/runtime"
cd "$g/checks"
source "$here/PKGBUILD"
stage=$(mktemp -d "$PWD/check.XXXXXXXX")
trap 'rm -r -- "$stage"' EXIT
package=$pkgname-$pkgver-$pkgrel-aarch64.pkg.tar.zst
[[ $(pacman -Qp "$out/$package") == "$pkgname $pkgver-$pkgrel" ]]
bsdtar xOf "$out/$package" .PKGINFO | grep -Fx 'arch = aarch64'
bsdtar xf "$out/$package" -C "$stage" usr
lib=$stage/usr/lib
[[ -e $lib/dri/panfrost_dri.so && -e $lib/libvulkan_panfrost.so &&
   -e $lib/libVkLayer_MESA_device_select.so && ! -e $lib/libpanfrost_noop_drm_shim.so ]]
[[ -z $(find "$stage" -xtype l -print -quit) ]]
for f in "$lib"/*.so* "$lib"/dri/libdril_dri.so "$lib"/gbm/dri_gbm.so; do
    readelf -h "$f" | grep -q AArch64
    if readelf -d "$f" | grep -E 'RPATH|RUNPATH|libLLVM|libclang'; then exit 1; fi
    while read -r dep; do
        [[ -f $lib/$dep || -f $g/sysroot/usr/lib/$dep ]] || { echo "Missing $dep"; exit 1; }
    done < <(readelf -d "$f" | awk -F '[][]' '/NEEDED/ {print $2}')
done
cc=(clang --target=aarch64-unknown-linux-gnu --sysroot="$g/sysroot" \
    --gcc-toolchain="$g/sysroot/usr" -fuse-ld=lld -I"$m/include" -I. -O2 -Wall -Wextra -Werror)
"${cc[@]}" -I"$m/src" -I"$m/src/panfrost/model" "$here/model.c" \
    "$m/src/panfrost/model/pan_model.c" -o model
qemu=(timeout 45 "$g/host/usr/bin/qemu-aarch64-static" -L "$g/sysroot")
"${qemu[@]}" -E LD_LIBRARY_PATH="$g/sysroot/usr/lib" ./model
for n in vert frag comp; do glslang -V "$here/test.$n" --vn "$n" -o "$n.h"; done
"${cc[@]}" "$here/gles.c" -o "$out/checks/gles" -lEGL -lGLESv2
"${cc[@]}" -DDESKTOP_GL "$here/gles.c" -o "$out/checks/gl" -lEGL -lGL
"${cc[@]}" "$here/vulkan.c" -o "$out/checks/vulkan" -lvulkan
export XDG_DATA_DIRS=$stage/usr/share LIBGL_DRIVERS_PATH=$lib/dri GBM_BACKENDS_PATH=$lib/gbm
export __EGL_VENDOR_LIBRARY_FILENAMES=$stage/usr/share/glvnd/egl_vendor.d/50_mesa.json
export VK_DRIVER_FILES=$stage/usr/share/vulkan/icd.d/panfrost_icd.json
export PAN_GPU_ID=9080 EGL_PLATFORM=surfaceless
unset DISPLAY WAYLAND_DISPLAY
shim=$g/arm/src/panfrost/drm-shim/libpanfrost_noop_drm_shim.so
[[ -f $shim ]]
qemu+=(-E LD_LIBRARY_PATH="$lib:$g/sysroot/usr/lib" -E LD_PRELOAD="$shim")
"${qemu[@]}" "$g/sysroot/usr/bin/vulkaninfo" --summary > vulkaninfo.log
grep -E 'deviceName|apiVersion|driverID|driverInfo' vulkaninfo.log
grep -Fq "git-${_commit:0:10}" vulkaninfo.log
grep -Eq "apiVersion[[:space:]]*=[[:space:]]*1[.]3[.]" vulkaninfo.log
for i in gl gles vulkan; do
    "${qemu[@]}" "$out/checks/$i" --record-only | tee "$i.log"
    grep -Fq "git-${_commit:0:10}" "$i.log"
done
cd "$out"
sed -e "s/@PKGNAME@/$pkgname/g" -e "s/@SHA@/${_commit:0:10}/g" -e "s/@VERSION@/$pkgver-$pkgrel/g" "$here/preview.sh" > preview.sh
cp "$here/README.md" .
sha256sum "$package" checks/{gl,gles,vulkan} preview.sh README.md > SHA256SUMS
sha256sum -c SHA256SUMS
cd "$root/out"
archive=mesa-g77-combined-aarch64.tar.zst
bsdtar --zstd -cf "$archive" "mesa-g77-combined/$package" \
    mesa-g77-combined/{checks/gl,checks/gles,checks/vulkan,preview.sh,README.md,SHA256SUMS}
sha256sum "$archive" > "$archive.sha256"
