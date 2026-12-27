#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
export RENO_DISPLAY=phonewave
source "$(dirname "$0")/env.sh"
[[ $# == 2 ]] || { echo 'usage: phonewave.sh NAME RELEASE_DIRECTORY' >&2; exit 2; }
release=$(cd "$2" && pwd -P)
cd "$ROOT"
kernel_make reno5pro_defconfig
for fragment in v2 radios phonewave; do
    kernel_make "reno5pro-$fragment.config"
done
kernel_make Image headers "mediatek/$RENO_DTB.dtb"
exec "$ROOT/phonewave/devices/cph2201/boot/build-boot.sh" "$1" "$release/init_boot.img"
