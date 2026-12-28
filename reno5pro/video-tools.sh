#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Use the matching kernel build and its exported V4L2 and VCU headers.
set -euo pipefail
umask 077
source "$(dirname "$0")/env.sh"
[[ $# == 1 && -d $1 ]] || { echo 'usage: video-tools.sh STAGING_DIRECTORY' >&2; exit 2; }
root=$(cd "$1" && pwd -P)
cd "$ROOT"
grep -qx CONFIG_VIDEO_MEDIATEK_MT6885_VENC=y "$RENO_BUILD/.config"
bash "$RENO_TOOLS/vcu-stage.sh" "$root"
mkdir -p "$root/usr/bin"
for tool in test-jpeg test-vcu-dma test-venc; do
    clang/bin/clang --target=aarch64-linux-gnu -fuse-ld=lld -Os -static -nostdlib -nostdinc \
        -fno-stack-protector -fno-asynchronous-unwind-tables -ffreestanding -Wall -Werror \
        -isystem linux-7.4/tools/include/nolibc -isystem "$RENO_BUILD/usr/include" \
        -o "$root/usr/bin/$tool" "$RENO_TOOLS/$tool.c"
done
