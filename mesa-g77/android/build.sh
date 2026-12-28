#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Use Mesa's native compiler tools prepared by ../build.sh.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../../..")
g=$root/.work/g77
m=$root/mesa-stuff/mesa
d=$g/droidloom
ndk=${ANDROID_NDK_ROOT:-/opt/android-sdk/ndk/29.0.14206865}
tools=$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin
export TMPDIR=$root/.work/tmp TMP=$root/.work/tmp TEMP=$root/.work/tmp
export XDG_CACHE_HOME=$g/cache MESON_PACKAGE_CACHE_DIR=$g/cache/meson-packages PYTHONDONTWRITEBYTECODE=1
export PATH=$g/venv/bin:$g/host/usr/bin:$g/native-build/src/compiler/clc:$g/native-build/src/compiler/spirv:$g/native-build/src/panfrost/clc:$PATH
export LD_LIBRARY_PATH=$g/host/usr/lib
unset PKG_CONFIG_PATH
mkdir -p "$d/pkgconfig" "$d/tests" "$TMPDIR" "$MESON_PACKAGE_CACHE_DIR"
[[ -x $tools/aarch64-linux-android34-clang ]]
sha=$(git -C "$m" rev-parse HEAD)
[[ $sha == "$(cat "$here/revision")" ]] || { echo 'Check out the pinned mt6889/g77-android revision' >&2; exit 1; }
git -C "$m" diff --quiet HEAD --
wrap=$m/subprojects/libdrm.wrap
tarball=$MESON_PACKAGE_CACHE_DIR/$(sed -n 's/^source_filename = //p' "$wrap")
if [[ ! -f $tarball ]]; then
    curl -fL --retry 2 "$(sed -n 's/^source_url = //p' "$wrap")" -o "$tarball.part"
    mv "$tarball.part" "$tarball"
fi
echo "$(sed -n 's/^source_hash = //p' "$wrap")  $tarball" | sha256sum -c -
cat > "$d/pkgconfig/zlib.pc" <<'PC'
Name: zlib
Description: Android NDK zlib
Version: 1.2.13
Libs: -lz
PC
cat > "$d/android.ini" <<INI
[binaries]
c = '$tools/aarch64-linux-android34-clang'
cpp = '$tools/aarch64-linux-android34-clang++'
ar = '$tools/llvm-ar'
strip = '$tools/llvm-strip'
pkg-config = '/usr/bin/pkgconf'
[properties]
pkg_config_libdir = ['$d/pkgconfig']
needs_exe_wrapper = true
[host_machine]
system = 'android'
cpu_family = 'aarch64'
cpu = 'armv8-a'
endian = 'little'

[built-in options]
cpp_link_args = ['-static-libstdc++']
INI
setup=()
if [[ -e $d/arm/build.ninja ]]; then setup=(--reconfigure); fi
meson setup "${setup[@]}" "$d/arm" "$m" --cross-file "$d/android.ini" \
    --wrap-mode nodownload --buildtype release --optimization 2 -Db_ndebug=true \
    -Dplatforms=android -Dplatform-sdk-version=34 -Dandroid-stub=true -Dandroid-libbacktrace=disabled \
    -Dgallium-drivers=panfrost -Dvulkan-drivers=panfrost -Dallow-fallback-for=libdrm \
    -Dlibdrm:default_library=static -Dmesa-clc=system -Dprecomp-compiler=system \
    -Dllvm=disabled -Dlibunwind=disabled -Dvalgrind=disabled -Dpanfrost-rust=false \
    -Degl=enabled -Degl-lib-suffix=_mesa -Dgles-lib-suffix=_mesa -Dgbm=disabled \
    -Dglx=disabled -Dgles2=enabled -Dgles1=enabled -Dexpat=disabled -Dzstd=disabled -Dspirv-tools=disabled
ninja -C "$d/arm" -j "${JOBS:-6}"
meson install -C "$d/arm" --no-rebuild --strip --destdir "$d/stage"
lib=$d/stage/usr/local/lib
for f in "$lib"/lib{EGL_mesa,GLESv1_CM_mesa,GLESv2_mesa,gallium_dri,vulkan_panfrost}.so; do
    readelf -h "$f" | grep -q AArch64
    if readelf -d "$f" | grep -E 'RPATH|RUNPATH|libdrm.so|libc++_shared|libLLVM'; then exit 1; fi
done
readelf --dyn-syms -W "$lib/libvulkan_panfrost.so" | grep -E ' GLOBAL .* HMI$'
grep -F "git-${sha:0:10}" "$d/arm/src/git_sha1.h"
cd "$here/.."
for n in vert frag comp; do glslang -V test."$n" --vn "$n" -o "$d/tests/$n.h"; done
cc=("$tools/aarch64-linux-android35-clang" -O2 -Wall -Wextra -Werror -I"$m/include" -I"$d/tests")
"${cc[@]}" vulkan.c -o "$d/tests/vktest" -lvulkan
"${cc[@]}" android/queues.c -o "$d/tests/queues" -lvulkan
"${cc[@]}" gles.c -o "$d/tests/gltest" -lEGL -lGLESv3
"${cc[@]}" android/window.c -o "$d/tests/window" -lEGL -lGLESv3 -lmediandk -landroid -lvulkan
"${cc[@]}" android/yv12.c -o "$d/tests/yvtest" -lEGL -landroid
