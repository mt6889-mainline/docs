#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Stage the handset runtime and the ARM32 allocator only in a private test root.
set -euo pipefail
umask 077
source "$(dirname "$0")/env.sh"
[[ $# == 1 ]] || { echo 'usage: vcu-stage.sh PROJECT_RAMDISK_DIRECTORY' >&2; exit 2; }
r=$(cd "$1" && pwd -P)
ndk=${ANDROID_NDK_HOME:-/opt/android-sdk/ndk/29.0.14206865}
cc="$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/armv7a-linux-androideabi31-clang"
[[ -x $cc ]] || { echo 'Set ANDROID_NDK_HOME to an Android NDK installation' >&2; exit 1; }
grep -q MTK_VCU_TEST_BUFFER "$RENO_BUILD/usr/include/linux/mtk-vcu.h"
python3 "$RENO_TOOLS/vcu-tools.py" install "$r"
"$cc" -Os -fPIC -shared -Wall -Werror -Wl,-z,defs -idirafter "$RENO_BUILD/usr/include" \
    "$RENO_TOOLS/vcu-ion.c" -o "$r/vendor/lib/libvcu-ion.so"
if [[ ${RENO_DISPLAY:-lk} == phonewave ]]; then
    install -m700 "$RENO_TOOLS/vcu-probe.sh" "$r/vcu-probe.sh"
fi
mkdir -p "$r/vendor/etc"
ffmpeg -nostdin -v error -y -f lavfi -i color=c=gray:size=320x256:rate=30 \
    -frames:v 1 -c:v libx264 -profile:v main -level:v 3.1 -x264-params keyint=1:bframes=0:ref=1 \
    -bsf:v filter_units=remove_types=6 -f h264 "$r/vendor/etc/vcu-test.264"
ffmpeg -nostdin -v error -xerror -i "$r/vendor/etc/vcu-test.264" -frames:v 1 -f null -
# drv_getchipname() uses fread(model, 1024, 1, stream) before checking the SoC.
printf '%s\0' 'mediatek,mt6885' >"$r/vendor/etc/vcu-model"
truncate -s 1024 "$r/vendor/etc/vcu-model"
