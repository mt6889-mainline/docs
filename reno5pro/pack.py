#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a CPH2201 boot v2 image, preserving the LK DT table and board metadata."""
from pathlib import Path
import argparse
import gzip
import os
import hashlib
import struct

from boot_checks import require_droidloom_binder

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output', type=Path)
parser.add_argument('ramdisk', type=Path)
parser.add_argument('--tail', type=Path, help='Phonewave EROFS filesystem')
args = parser.parse_args()

ROOT = Path(__file__).resolve().parents[2]
stock = (ROOT / 'boot.img').read_bytes()
assert hashlib.sha256(stock).hexdigest() == 'e32c9f195afa9bbfce1e1d0b437eeab55cd3f018cba4e6a2de8a305d010278ec'
ks, ka, rs, ra, ss, sa, tags, page, version, osver = struct.unpack_from('<10I', stock, 8)
recovery, off, hs, ds, da = struct.unpack_from('<IQIIQ', stock, 1632)
assert version == 2 and hs == 1660 and not recovery and not ss and tags == da
align = lambda n: (n + page - 1) // page * page
start = page + align(ks) + align(rs)
dtb = stock[start:start+ds]
assert dtb == (ROOT / 'AIK/AIK-Linux/split_img/boot.img-dtb').read_bytes()
build = Path(os.environ.get('RENO_BUILD', ROOT / '.work/kernel')) / 'arch/arm64'
image = bytearray((build / 'boot/Image').read_bytes())
if args.tail:
    try:
        require_droidloom_binder(image)
    except ValueError as error:
        parser.error(str(error))
board = (build / 'kernel/reno5pro-board.dtb').read_bytes()
assert image.count(board) == 1 and image[56:60] == b'ARMd'
assert ka + struct.unpack_from('<Q',image,16)[0] < ra
struct.pack_into('<Q', image, 8, ka - 0x40000000)
kernel = bytearray(gzip.compress(image, compresslevel=9, mtime=0))
kernel[9] = stock[page+9]
assert kernel[:10] == stock[page:page+10] and gzip.decompress(kernel) == image
ramdisk = args.ramdisk.read_bytes()
assert ra + len(ramdisk) < tags and b'init\0' in gzip.decompress(ramdisk)
header = bytearray(stock[:page])
struct.pack_into('<I',header,8,len(kernel))
struct.pack_into('<I',header,16,len(ramdisk))
digest = hashlib.sha1()
for part in (kernel,ramdisk,b'',b'',dtb):
    digest.update(part)
    digest.update(struct.pack('<I',len(part)))
header[576:608] = digest.digest().ljust(32,b'\0')
boot = header + b''.join(p.ljust(align(len(p)),b'\0') for p in (kernel,ramdisk,dtb))
if args.tail:
    tail = args.tail.read_bytes()
    if tail[1024:1028] != bytes.fromhex('e2e1f5e0') or len(tail) % 4096:
        parser.error('Expected a 4 KiB aligned EROFS image')
    # Phonewave derives fsoffset from the padded v2 header entries.
    boot += bytes(-len(boot) % 4096)
    print(f'EROFS offset {len(boot)} length {len(tail)}')
    boot += tail
if len(boot) >= len(stock) - 65536:
    parser.error('Payload exceeds the CPH2201 boot partition with AVB space reserved')
args.output.write_bytes(boot)
print('LK v2 kernel %d ramdisk %d DT table %d payload %d' % (len(kernel),len(ramdisk),len(dtb),len(boot)))
