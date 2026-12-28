#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Collect or stage the CPH2201's own 32-bit VCU service and ELF dependencies."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

WORK = Path(__file__).resolve().parents[2] / '.work'
DEVICE = WORK / 'device'
CACHE = DEVICE / 'vpud-runtime'
LINKER = '/apex/com.android.runtime/bin/linker'
DAEMON = '/vendor/bin/vpud'
LIBS = ('/vendor/lib/mt6885', '/vendor/lib', '/apex/com.android.runtime/lib/bionic',
        '/apex/com.android.vndk.v31/lib', '/system/lib')


def collect():
    serial = (DEVICE / 'serial').read_text().strip()

    def read(cmd):
        return subprocess.check_output(['adb', '-s', serial, 'exec-out', 'su', '-c', cmd],
                                       timeout=30)

    if read('getprop ro.product.model').strip() != b'CPH2201':
        raise SystemExit('Expected CPH2201 running Android')
    if CACHE.exists():
        raise SystemExit('VCU runtime already collected')
    maps = read('cat /proc/$(pidof vpud)/maps').decode().splitlines()
    paths = {line.split()[-1] for line in maps}
    queue = [(DAEMON, 'vendor/bin/vpud'), (LINKER, 'system/bin/linker')]
    with tempfile.TemporaryDirectory(dir=DEVICE) as tmp:
        root = Path(tmp) / 'files'
        manifest = []
        while queue:
            source, target = queue.pop(0)
            elf = root / target
            if elf.exists():
                continue
            data = read('cat ' + source)
            digest = hashlib.sha256(data).hexdigest()
            if not data.startswith(b'\x7fELF\x01\x01') or not read('sha256sum ' + source).startswith(
                    digest.encode() + b' '):
                raise SystemExit('Invalid ARM32 ELF or readback mismatch for ' + source)
            elf.parent.mkdir(exist_ok=True, parents=True)
            elf.write_bytes(data)
            meta = subprocess.check_output(['readelf', '-Whd', elf], text=True)
            if not re.search(r'Machine:\s+ARM\s*$', meta, re.MULTILINE):
                raise SystemExit('Unexpected architecture in ' + source)
            manifest.append(f'{digest}  {target}')
            for lib in re.findall(r'\(NEEDED\).*?\[([\w.+@-]+)\]', meta):
                if lib == "ld-android.so":  # The ELF interpreter supplies this SONAME.
                    continue
                name = next((d + '/' + lib for d in LIBS if d + '/' + lib in paths), None)
                if not name:
                    raise SystemExit('Missing vpud dependency ' + lib)
                queue.append((name, 'vendor/lib/' + lib))
        (root / 'SHA256SUMS').write_text('\n'.join(manifest) + '\n')
        (root / 'serial').write_text(serial)
        root.rename(CACHE)
    print('Collected', len(manifest), 'verified ARM32 files for vpud')


def install_venc_rc(library, root):
    """Stage the two rate-control images observed in the CPH2201 encoder jobs."""
    profiles = {
        'h264': ('00000000 04010000 25101920 16361300',
                 '4366f24e0f4645b74a9e2b32cf8a3514dd8f732ec55911477e00aa9eee6231b6'),
        'hevc': ('00000000 fa000000 25101920 32261000',
                 'c24b6c1086eba79b4aa175c386c3afe230c42fd4f9af81d5b9e8ed96126bfee5'),
    }
    for codec, (prefix, digest) in profiles.items():
        # Multiple generations of RCPU code live in the same library.
        header = bytes.fromhex(prefix)
        start = library.find(header)
        if start < 0 or library.find(header, start + 1) >= 0:
            raise SystemExit(f'Missing or ambiguous MT6885 {codec} rate-control image')
        image = library[start:start + 0x8040]
        if hashlib.sha256(image).hexdigest() != digest:
            raise SystemExit(f'Unexpected MT6885 {codec} rate-control firmware')
        target = root / f'usr/lib/firmware/mediatek/mt6885/venc-{codec}-rc.bin'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(image)
        target.chmod(0o600)


def install(root, firmware_only=False):
    if root.resolve().parent != WORK.resolve() or not root.is_dir():
        raise SystemExit('Expected a project ramdisk directory')
    if (CACHE / 'serial').read_text() != (DEVICE / 'serial').read_text().strip():
        raise SystemExit('VPUD runtime belongs to a different handset')
    have_rc = False
    for line in (CACHE / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split()
        if not re.fullmatch(r'system/bin/linker|vendor/bin/vpud|vendor/lib/[\w.+@-]+\.so', name):
            raise SystemExit('Invalid file name in vpud manifest')
        if firmware_only and name != 'vendor/lib/libvcodecdrv.so':
            continue
        data = (CACHE / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit('Invalid cached file ' + name)
        if name == 'vendor/lib/libvcodecdrv.so':
            install_venc_rc(data, root)
            have_rc = True
        if firmware_only:
            continue
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        file.chmod(0o755 if '/bin/' in name else 0o644)
    if not have_rc:
        raise SystemExit('No verified encoder library in the VCU manifest')
    if firmware_only:
        return
    (root / 'linkerconfig').mkdir(exist_ok=True)
    (root / 'linkerconfig/ld.config.txt').write_text(
        'dir.vcu = /vendor/bin\n[vcu]\nnamespace.default.isolated = false\n'
        'namespace.default.search.paths = /vendor/lib\n')


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('collect')
    stage = sub.add_parser('install')
    stage.add_argument('root', type=Path)
    stage.add_argument('--firmware-only', action='store_true',
                       help='stage just the encoder firmware for the Phonewave boot tail')
    args = parser.parse_args()
    if args.action == 'collect':
        collect()
    else:
        install(args.root, args.firmware_only)
