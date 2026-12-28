#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Verify address notifications for unrelated virtual interfaces on the
# patched CPH2201 kernel. Both veth endpoints live in a fresh namespace.
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run as root on the phone.' >&2; exit 1; }
grep -Fxzq 'oppo,cph2201' /proc/device-tree/compatible
[[ -e /sys/class/net/wlan1/phy80211 ]] || { echo 'Start Wi-Fi first.' >&2; exit 1; }
check_kernel() {
    [[ $(cat /sys/kernel/rcu_stall_count) == 0 && $(cat /sys/kernel/oops_count) == 0 ]] || {
        echo 'Check the kernel journal for a stall or oops.' >&2
        exit 1
    }
}
check_kernel
before=$(readlink /proc/self/ns/net)
export before
unshare --net bash -s <<'CHECK'
set -euo pipefail
[[ $(readlink /proc/self/ns/net) != "$before" ]]
for name in wlan0 p2p0; do
    ip link add "$name" type veth peer name peer0
    ip link set dev peer0 up
    ip link set dev "$name" up
    for i in {1..64}; do
        echo "addr add 192.0.2.2/30 dev $name"
        echo "addr del 192.0.2.2/30 dev $name"
    done | ip -batch -
    [[ -z $(ip -o -4 addr show dev "$name") ]]
    ip link del "$name"
    echo "$name completed 64 IPv4 add/remove cycles"
done
CHECK
check_kernel
printf 'Host wlan1 operstate %s\n' "$(cat /sys/class/net/wlan1/operstate)"
