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
if [[ ${RENO_DISPLAY:-lk} == phonewave ]]; then
    fixture="$r/vendor/etc/vcu-test"
    ffmpeg -nostdin -v error -y -f lavfi -i color=c=gray:size=320x256:rate=30 \
        -frames:v 1 -c:v libx265 -x265-params pools=1:frame-threads=1:log-level=error:bframes=0:ref=1 \
        -bsf:v filter_units=remove_types=39 -f hevc "$fixture.hevc"
    ffmpeg -nostdin -v error -xerror -i "$fixture.hevc" -frames:v 1 -f null -
    ffmpeg -nostdin -v error -y -f lavfi -i color=c=gray:size=320x256:rate=30 \
        -frames:v 1 -c:v libvpx-vp9 -threads 1 -f ivf "$fixture.ivf"
    ffmpeg -nostdin -v error -xerror -i "$fixture.ivf" -frames:v 1 -f null -
    # Extract exactly one compressed frame. The VCU accepts no IVF container.
    python3 - "$fixture" <<'PY'
import struct
import sys
from pathlib import Path

base = Path(sys.argv[1])
data = base.with_suffix('.ivf').read_bytes()
if (len(data) <= 44 or data[:4] != b'DKIF' or data[8:12] != b'VP90' or
        struct.unpack_from('<H', data, 6)[0] != 32 or
        struct.unpack_from('<I', data, 32)[0] != len(data) - 44):
    raise SystemExit('Expected one VP9 frame in IVF')
base.with_suffix('.vp9').write_bytes(data[44:])
base.with_suffix('.ivf').unlink()
PY
fi
