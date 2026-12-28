#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Run as root inside a staged Phonewave diagnostic directory on the handset.
set -euo pipefail
ulimit -c 0
cd "$(dirname "$0")"
[[ $EUID == 0 && $PWD == /run/* && -x vendor/bin/vpud && -c /dev/vcu ]]
grep -aq 'oppo,cph2201' /proc/device-tree/compatible
grep -aq 'mediatek,mt6885' /proc/device-tree/compatible
[[ $(stat -c %s vendor/etc/vcu-model) == 1024 ]]
if [[ $(readlink /proc/self/ns/mnt) == "$(readlink /proc/1/ns/mnt)" ]]; then
    exec unshare --mount --propagation private bash "$PWD/vcu-probe.sh"
fi
mount --make-rprivate /
mkdir -p dev/socket proc sys/firmware/devicetree/base
for node in vcu null zero urandom random; do
    touch "dev/$node"
    mount --bind "/dev/$node" "dev/$node"
done
mount --bind /proc proc
mount -o remount,bind,ro proc
cp vendor/etc/vcu-model sys/firmware/devicetree/base/model
cp /proc/device-tree/compatible sys/firmware/devicetree/base/compatible
# Keep the ARM32 adapter and fixture settings out of the host's environment.
python3 -B - <<'PY'
import os
import socket
import subprocess
import time

path = 'dev/socket/logdw'
if os.path.exists(path):
    os.unlink(path)
log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
log.bind(path)
log.settimeout(0.1)

def enter():
    os.chroot('.')
    os.chdir('/')

service = subprocess.Popen(['/vendor/bin/vpud'], preexec_fn=enter, env={
    'ANDROID_ROOT': '/system', 'PATH': '/vendor/bin:/system/bin',
    'LD_PRELOAD': '/vendor/lib/libvcu-ion.so', 'VCU_TEST_HEADERS': '1',
})
try:
    deadline = time.monotonic() + 6
    count = 0
    while time.monotonic() < deadline:
        try:
            data = log.recv(8192)
        except socket.timeout:
            if service.poll() is not None:
                raise SystemExit(f'vpud exited early ({service.returncode})')
            continue
        # Only the private Android logger socket is present inside this root.
        if count < 128:
            message = data[12:].rstrip(b'\0').replace(b'\0', b' ')
            print(message.decode('utf-8', 'replace').strip()[:400], flush=True)
        count += 1
finally:
    if service.poll() is None:
        service.kill()
    service.wait(timeout=3)
    log.close()
    os.unlink(path)
PY
