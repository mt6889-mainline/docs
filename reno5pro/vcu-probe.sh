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
case ${VCU_TEST_CODEC:-h264} in
    h264) ;;
    hevc) [[ -s vendor/etc/vcu-test.hevc ]] ;;
    vp9) [[ ${VCU_INSPECT_NV12:-0} == 0 && -s vendor/etc/vcu-test.$VCU_TEST_CODEC ]] ;;
    *) echo 'VCU_TEST_CODEC must be h264, hevc or vp9' >&2; exit 2 ;;
esac
unshare --mount --propagation private bash -seu <<'PROBE'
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
import re
import socket
import subprocess
import time

def verify_session(messages, codec, inspect):
    required = [
        'mtk-vcu: daemon online',
        f'mtk-vcu-test: {codec} decoder configured for 320x256',
        f'mtk-vcu-test: {codec} decoder session opened and closed',
    ]
    header = re.compile(rf'mtk-vcu: {codec} decoder parsed 320x256 8-bit sequence header, '
                        r'MT21S 122880 bytes, DPB ([1-9][0-9]?)')
    counts = [int(m[1]) for line in messages if (m := header.fullmatch(line))]
    if len(counts) != 1 or counts[0] > 64:
        raise SystemExit(f'{codec} missing or invalid decoder layout')
    if codec != 'VP9':
        required.extend([
            f'mtk-vcu-test: {codec} encoder configured for 320x256',
            f'mtk-vcu-test: {codec} encoder session opened and closed',
            'mtk-vcu: HEVC encoder VPS, SPS and PPS: 79 bytes' if codec == 'HEVC'
            else 'mtk-vcu: H264 encoder SPS and PPS: 30 bytes',
        ])
        if inspect:
            required.append(f'mtk-vcu: {codec} encoder inspected NV12 job, hardware execution disabled')
    for event in required:
        if messages.count(event) != 1:
            raise SystemExit(f'missing or duplicate VCU event: {event}')
    if any('failed' in line for line in messages):
        raise SystemExit('VCU reported a failure during the probe')
    print(f'{codec} session and headers passed, MT21S 122880 bytes, DPB {counts[0]}. '
          'This probe does not process frames.')


def read_messages(fd):
    messages = []
    while True:
        try:
            record = os.read(fd, 65536)
        except BlockingIOError:
            return messages
        if not record:
            return messages
        line = record.partition(b';')[2].partition(b'\n')[0]
        if line.startswith((b'mtk-vcu: ', b'mtk-vcu-test: ', b'mtk-vcu-gce: ')):
            messages.append(line.decode('utf-8', 'replace'))


path = 'dev/socket/logdw'
if os.path.exists(path):
    os.unlink(path)
log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
log.bind(path)
log.settimeout(0.1)

def enter():
    os.chroot('.')
    os.chdir('/')

# Read only records produced during this run. Never pass the log fd to vpud.
kmsg = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
os.lseek(kmsg, 0, os.SEEK_END)
codec = os.getenv('VCU_TEST_CODEC', 'h264')
inspect = os.getenv('VCU_INSPECT_NV12') == '1'
service = subprocess.Popen(['/vendor/bin/vpud'], preexec_fn=enter, env={
    'ANDROID_ROOT': '/system', 'PATH': '/vendor/bin:/system/bin',
    'LD_PRELOAD': '/vendor/lib/libvcu-ion.so', 'VCU_TEST_HEADERS': '1',
    'VCU_TEST_CODEC': codec,
    **({'VCU_INSPECT_NV12': '1'} if inspect else {}),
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
    if service.poll() is not None:
        raise SystemExit(f'vpud exited early ({service.returncode})')
    verify_session(read_messages(kmsg), codec.upper(), inspect)
finally:
    os.close(kmsg)
    if service.poll() is None:
        service.kill()
    service.wait(timeout=3)
    log.close()
    os.unlink(path)
PY
PROBE
