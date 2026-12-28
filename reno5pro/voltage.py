#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Show and temporarily adjust CPU, GPU and VCORE settings on CPH2201."""

import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import signal
import sys
import time


CPU = Path('/sys/devices/system/cpu/cpufreq')
DEVFREQ = Path('/sys/class/devfreq')
DRAM = DEVFREQ / '10012000.system-controller'
GPU = DEVFREQ / '13000000.gpu'
DEVICES = {'little': CPU / 'policy0', 'big': CPU / 'policy4', 'gpu': GPU / 'device'}
VCORE = DRAM / 'device/vcore_min_gear'
OFFSETS = range(-25000, 1, 6250)


def read(path):
    return int(path.read_text().strip())


def write(path, value):
    path.write_text(f'{value}\n')
    if read(path) != value:
        raise RuntimeError(f'{path.name} did not retain {value}')


def interrupted(signum, frame):
    raise InterruptedError(f'signal {signum}')


@contextmanager
def control():
    # Serialize writers across all copies of the tool. A second timed trial
    # must never restore the first trial's offset after that trial has ended.
    fd = os.open(CPU, os.O_DIRECTORY | os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('another voltage trial is running') from exc
        yield
    finally:
        os.close(fd)


@contextmanager
def trial(path, value):
    previous = read(path)
    try:
        write(path, value)
        yield
    finally:
        for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
            signal.signal(sig, signal.SIG_IGN)
        if read(path) == value:
            write(path, previous)
            print(f'Restored {path.name} to {previous}', flush=True)
        else:
            print(f'{path.name} changed independently, leaving it alone', file=sys.stderr)


def status():
    for name, directory in DEVICES.items():
        clock = GPU / 'cur_freq' if name == 'gpu' else directory / 'cpuinfo_cur_freq'
        # Sysfs has no atomic frequency/voltage snapshot. Avoid pairing a
        # selector with the clock reading from a different operating point.
        for _ in range(5):
            freq = read(clock)
            uv = read(directory / 'voltage_now_uv')
            if freq == read(clock):
                mhz = freq / (1e6 if name == 'gpu' else 1e3)
                label = f'{mhz:8.2f} MHz'
                break
        else:
            label = '    changing'
        offset = read(directory / 'voltage_offset_uv')
        print(f'{name:6} {label}  selector {uv:7} uV  trim {offset:6} uV')
    print(f"VCORE  {read(DRAM / 'device/vcore_now_uv')} uV  floor {read(VCORE)}  "
          f"DRAM {read(DRAM / 'cur_freq') // 1000000} MT/s", flush=True)


def reset():
    errors = []
    for path, value in [(VCORE, 3)] + [(d / 'voltage_offset_uv', 0) for d in DEVICES.values()]:
        try:
            write(path, value)
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))
    if errors:
        raise RuntimeError(', '.join(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('show')
    commands.add_parser('reset')
    trim = commands.add_parser('trim', help='set the runtime offset in microvolts')
    trim.add_argument('target', choices=DEVICES)
    trim.add_argument('offset', type=int, choices=OFFSETS)
    core = commands.add_parser('vcore', help='set the minimum shared rail gear')
    core.add_argument('gear', type=int, choices=(2, 3))
    for command in (trim, core):
        command.add_argument('--seconds', type=int, help='restore the previous value after this interval')
    args = parser.parse_args()
    compatible = Path('/proc/device-tree/compatible').read_bytes().split(b'\0')
    if b'oppo,cph2201' not in compatible:
        parser.error('expected OPPO CPH2201')
    if args.command == 'show':
        return status()
    if os.geteuid():
        parser.error('run as root to change voltage settings')
    with control():
        apply(args, parser)


def apply(args, parser):
    if args.command == 'reset':
        reset()
        return status()
    if args.command == 'trim':
        path, value = DEVICES[args.target] / 'voltage_offset_uv', args.offset
    else:
        path, value = VCORE, args.gear
    if args.seconds is None:
        write(path, value)
    else:
        if not 1 <= args.seconds <= 3600:
            parser.error('choose a trial between 1 and 3600 seconds')
        for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
            signal.signal(sig, interrupted)
        with trial(path, value):
            status()
            time.sleep(args.seconds)
    status()


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'Voltage control failed ({exc})', file=sys.stderr)
        sys.exit(1)
