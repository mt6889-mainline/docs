#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$G"
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS PKG_CONFIG_LIBDIR PKG_CONFIG_SYSROOT_DIR
export PKG_CONFIG_PATH=$G/host/usr/lib/pkgconfig:$G/host/usr/share/pkgconfig
export LD_LIBRARY_PATH=$G/host/usr/lib
export CC=clang CXX=clang++ CC_FOR_BUILD=clang CXX_FOR_BUILD=clang++
jobs=${JOBS:-5}
meson setup native-build "$M" --wrap-mode=nofallback --buildtype plain \
  --optimization=1 -Db_ndebug=true -Dgallium-drivers=panfrost -Dpanfrost-rust=false \
  -Dvulkan-drivers= -Dplatforms= -Dglx=disabled -Degl=disabled -Dgbm=disabled \
  -Dgles1=disabled -Dgles2=disabled -Dllvm=enabled -Dvalgrind=disabled \
  -Dlibunwind=disabled -Dmesa-clc=enabled -Dprecomp-compiler=enabled \
  -Dcpp_link_args=-fuse-ld=lld -Dc_link_args=-fuse-ld=lld
ninja -C native-build -j "$jobs" src/compiler/clc/mesa_clc \
  src/compiler/spirv/vtn_bindgen2 src/panfrost/clc/panfrost_compile
export PATH=$G/native-build/src/compiler/clc:$G/native-build/src/compiler/spirv:$G/native-build/src/panfrost/clc:$PATH
unset PKG_CONFIG_PATH
cat > cross.ini <<END
[binaries]
c = ['clang', '--target=aarch64-unknown-linux-gnu', '--sysroot=$G/sysroot', '--gcc-toolchain=$G/sysroot/usr']
cpp = ['clang++', '--target=aarch64-unknown-linux-gnu', '--sysroot=$G/sysroot', '--gcc-toolchain=$G/sysroot/usr']
ar = 'llvm-ar'
strip = 'aarch64-linux-gnu-strip'
pkg-config = 'pkg-config'
wayland-scanner = '/usr/bin/wayland-scanner'
[built-in options]
c_link_args = ['-fuse-ld=lld', '-Wl,-z,relro,-z,now']
cpp_link_args = ['-fuse-ld=lld', '-Wl,-z,relro,-z,now']
c_args = ['-ffile-prefix-map=$ROOT=.', '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2']
cpp_args = ['-ffile-prefix-map=$ROOT=.', '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2']
[properties]
sys_root = '$G/sysroot'
pkg_config_libdir = ['$G/sysroot/usr/lib/pkgconfig', '$G/sysroot/usr/share/pkgconfig']
[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
END
meson setup "$M" arm --cross-file cross.ini --prefix /usr --libexecdir lib --libdir \
  lib --buildtype plain --optimization 2 --wrap-mode nofallback -Db_ndebug=true \
  -Dplatforms=x11,wayland -Dgallium-drivers=panfrost -Dgallium-extra-hud=true \
  -Dgallium-rusticl=false -Dgallium-va=disabled -Dgles1=disabled -Dgles2=enabled \
  -Dglvnd=enabled -Dglx=dri -Dgbm=enabled -Degl=enabled -Dlibunwind=disabled \
  -Dllvm=disabled -Dmesa-clc=system -Dprecomp-compiler=system -Dpanfrost-rust=false \
  -Dlmsensors=disabled -Dvalgrind=disabled -Dvideo-codecs= -Dvulkan-drivers=panfrost \
  -Dvulkan-layers=device-select -Dvulkan-manifest-per-architecture=false \
  -Dtools=drm-shim
ninja -C arm -j "$jobs"
