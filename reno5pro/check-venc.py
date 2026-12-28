#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Independently decode and check the synthetic output of test-venc."""
import argparse
import json
import subprocess
from pathlib import Path

WIDTH, HEIGHT = 320, 256
PIXELS = WIDTH * HEIGHT
FRAME = PIXELS * 3 // 2


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout


def verify(path, count, codec):
    if not 1 <= count <= 300 or not 0 < path.stat().st_size <= (65536 + 128) * count:
        raise ValueError('invalid frame count or stream size')
    probe = json.loads(run('ffprobe', '-v', 'error', '-f', codec, '-show_entries',
                           'frame=width,height,pix_fmt,key_frame,pict_type',
                           '-of', 'json', str(path)))
    frames = probe.get('frames', [])
    if len(frames) != count:
        raise ValueError(f'expected {count} pictures, got {len(frames)}')
    for i, frame in enumerate(frames):
        if (frame['width'], frame['height'], frame['pix_fmt'], frame['key_frame'],
                frame['pict_type']) != (WIDTH, HEIGHT, 'yuv420p', 1, 'I'):
            raise ValueError(f'frame {i} has unexpected properties {frame}')
    pixels = run('ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-err_detect', 'explode',
                 '-hwaccel', 'none', '-c:v', codec, '-f', codec, '-i', str(path),
                 '-fps_mode', 'passthrough', '-pix_fmt', 'yuv420p', '-f', 'rawvideo', '-')
    if len(pixels) != FRAME * count:
        raise ValueError(f'decoded {len(pixels)} bytes, expected {FRAME * count}')
    worst = 0
    for i in range(count):
        picture = pixels[i * FRAME:(i + 1) * FRAME]
        expected = (208, 48) if i % 2 else (48, 208)
        planes = (picture[:PIXELS // 2], picture[PIXELS // 2:PIXELS],
                  picture[PIXELS:PIXELS * 5 // 4], picture[PIXELS * 5 // 4:])
        for name, plane, value in zip(('top', 'bottom', 'U', 'V'), planes, (*expected, 128, 128)):
            error = sum(abs(x - value) for x in plane) / len(plane)
            if error > 8:
                raise ValueError(f'frame {i} {name} mean absolute error {error:.2f} exceeds 8')
            worst = max(worst, error)
    print(f'{count} {codec.upper()} keyframes, {WIDTH}x{HEIGHT}, worst plane/half mean absolute error {worst:.2f}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stream', type=Path)
    parser.add_argument('frames', type=int, nargs='?', default=2)
    parser.add_argument('--codec', choices=('h264', 'hevc'), default='h264')
    args = parser.parse_args()
    try:
        verify(args.stream.resolve(), args.frames, args.codec)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f'encoder output check failed: {error}') from error
