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
if [[ ${RENO_VIDEO:-0} == 1 ]]; then
    kernel_make reno5pro-video.config
    for opt in COMPAT VIDEO_MEDIATEK_JPEG VIDEO_MEDIATEK_VCU VIDEO_MEDIATEK_VCU_DMA \
               VIDEO_MEDIATEK_VCU_GCE VIDEO_MEDIATEK_VCU_TEST \
               VIDEO_MEDIATEK_MT6885_VENC MTK_COMBO; do
        grep -qx "CONFIG_$opt=y" "$RENO_BUILD/.config"
    done
fi
if [[ ${RENO_OTG:-0} == 1 ]]; then
    kernel_make reno5pro-otg.config
    for opt in USB_MTU3_DUAL_ROLE USB_XHCI_MTK TYPEC_MT6360 USB_HID HIDRAW; do
        grep -qx "CONFIG_$opt=y" "$RENO_BUILD/.config"
    done
fi
if [[ ${RENO_PERIPHERALS:-0} == 1 ]]; then
    kernel_make reno5pro-peripherals.config
    for opt in MTK_COMBO TEE TRUSTONIC_TEE TEE_FP MTK_GPS_SUPPORT; do
        grep -qx "CONFIG_$opt=y" "$RENO_BUILD/.config"
    done
fi
kernel_make Image headers "mediatek/$RENO_DTB.dtb"
exec "$ROOT/phonewave/devices/cph2201/boot/build-boot.sh" "$1" "$release/init_boot.img"
