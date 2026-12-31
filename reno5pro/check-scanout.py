#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check MT6885 display buffer headroom without changing the active display."""

import argparse
import fcntl
from pathlib import Path
import struct


DISPLAY = '14116000.display'
PAGES = 2573
PAGE_SIZE = 4096
BUFFER_BYTES = PAGES * PAGE_SIZE
FULL_SET = 9
FRAMEBUFFERS = Path('/sys/kernel/debug/dri') / DISPLAY / 'framebuffer'
# include/uapi/drm/{drm,drm_mode}.h, arm64 DRM_IOWR.
CREATE = struct.Struct('=6IQ')
DESTROY = struct.Struct('=I')


def drm_iowr(number, layout):
    return (3 << 30) | (layout.size << 16) | (ord('d') << 8) | number


def free_kib():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('CmaFree:'):
            return int(line.split()[1])
    raise RuntimeError('no CMA pool')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allocate', action='store_true',
                        help='temporarily test the peak of two nine-buffer sets')
    args = parser.parse_args()
    cards = [card.name for card in Path('/sys/class/drm').glob('card[0-9]*')
             if '-' not in card.name and (card / 'device').resolve().name == DISPLAY]
    if len(cards) != 1:
        parser.error('expected one MT6885 display controller')
    frames = FRAMEBUFFERS.read_text().split('framebuffer[')[1:]
    count = sum('allocated by = deniald' in fb and 'size=1080x2400' in fb
                and f'size={BUFFER_BYTES}' in fb for fb in frames)
    available = free_kib()
    print(f'framebuffers {len(frames)}, Denial full-size {count}, CMA free {available} KiB')
    if not args.allocate:
        return
    extra = 2 * FULL_SET - count
    if not 4 <= count <= FULL_SET or available < extra * (BUFFER_BYTES // 1024) + 24 * 1024:
        parser.error('need 4 to 9 Denial buffers and at least 24 MiB spare after the test')
    # These are private GEM handles. Never map, display or export any buffer.
    # Closing the file also releases its handles after a partial allocation.
    with (Path('/dev/dri') / cards[0]).open('r+b', buffering=0) as card:
        handles = []
        for _ in range(extra):
            # Match the page count of the padded objects, independent of
            # the visible geometry. Each synthetic row is one 4 KiB page.
            req = CREATE.pack(PAGES, PAGE_SIZE // 4, 32, 0, 0, 0, 0)
            result = fcntl.ioctl(card, drm_iowr(0xb2, CREATE), req)
            handle, pitch, size = CREATE.unpack(result)[4:]
            if not handle or pitch != PAGE_SIZE or size != BUFFER_BYTES:
                raise RuntimeError('unexpected display buffer layout')
            handles.append(handle)
        print(f'{extra} extra buffers, pitch {pitch}, {size} bytes each, '
              f'CMA free {free_kib()} KiB')
        for handle in reversed(handles):
            fcntl.ioctl(card, drm_iowr(0xb4, DESTROY), DESTROY.pack(handle))
    print(f'released all temporary buffers, CMA free {free_kib()} KiB')


if __name__ == '__main__':
    main()
