#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Show and adjust CPU, CCI, GPU, VCORE and DRAM settings on CPH2201."""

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
CCI = DEVFREQ / 'cci'
DEVICES = {'little': CPU / 'policy0', 'big': CPU / 'policy4',
           'cci': CCI / 'device', 'gpu': GPU / 'device'}
VCORE = DRAM / 'device/vcore_min_gear'
DRAM_RATE = CCI / 'device/dram_rate_mts'
DRAM_SPEEDS = ('auto', '1534', '1866', '2366', '3068', '3733')
OFFSETS = range(-25000, 1, 6250)


def read(path):
    return int(path.read_text().strip())


def write(path, value):
    path.write_text(f'{value}\n')
    if read(path) != value:
        raise RuntimeError(f'{path.name} did not retain {value}')


def dram_speed():
    return read(DRAM / 'cur_freq') // 1_000_000


def set_dram(value):
    if not DRAM_RATE.exists():
        raise RuntimeError('this kernel has no manual DRAM control')
    rates = {int(hz) for hz in (DRAM / 'available_frequencies').read_text().split()}
    if value and value * 1_000_000 not in rates:
        raise RuntimeError(f'{value} MT/s is unavailable on this kernel')
    previous = read(DRAM_RATE)
    try:
        write(DRAM_RATE, value)
        if value:
            for _ in range(20):
                time.sleep(0.005)
                if dram_speed() >= value:
                    return
            raise RuntimeError(f'DRAM did not reach {value} MT/s')
    except (OSError, RuntimeError, ValueError):
        if read(DRAM_RATE) == value:
            write(DRAM_RATE, previous)
        raise


def change(path, value):
    if path == DRAM_RATE:
        set_dram(value)
    else:
        write(path, value)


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
        change(path, value)
        yield
    finally:
        for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
            signal.signal(sig, signal.SIG_IGN)
        if read(path) == value:
            change(path, previous)
            print(f'Restored {path.name} to {previous}', flush=True)
        else:
            print(f'{path.name} changed independently, leaving it alone', file=sys.stderr)


def status():
    for name, directory in DEVICES.items():
        if name == 'cci' and not (directory / 'voltage_offset_uv').exists():
            continue
        devfreq = name in ('gpu', 'cci')
        clock = directory.parent / 'cur_freq' if devfreq else directory / 'cpuinfo_cur_freq'
        # Sysfs has no atomic frequency/voltage snapshot. Avoid pairing a
        # selector with the clock reading from a different operating point.
        for _ in range(5):
            freq = read(clock)
            uv = read(directory / 'voltage_now_uv')
            offset = read(directory / 'voltage_offset_uv')
            vote = read(directory / 'voltage_vote_uv') if name == 'cci' else None
            if freq == read(clock):
                mhz = freq / (1e6 if devfreq else 1e3)
                label = f'{mhz:8.2f} MHz'
                break
        else:
            label = '    changing'
        detail = f'  CCI request {vote} uV' if vote is not None else ''
        print(f'{name:6} {label}  selector {uv:7} uV  trim {offset:6} uV{detail}')
    print(f"VCORE  {read(DRAM / 'device/vcore_now_uv')} uV  floor {read(VCORE)}")
    requested = read(DRAM_RATE) if DRAM_RATE.exists() else 0
    actual = dram_speed()
    mode = f'{requested} MT/s' if requested else 'auto'
    print(f'DRAM   {actual} MT/s  request {mode}', flush=True)
    if requested and actual > requested:
        print('Another bandwidth request is holding DRAM above this setting.')


def reset():
    errors = []
    settings = [(VCORE, 3)]
    for name, directory in DEVICES.items():
        path = directory / 'voltage_offset_uv'
        if name != 'cci' or path.exists():
            settings.append((path, 0))
    if DRAM_RATE.exists():
        settings.append((DRAM_RATE, 0))
    for path, value in settings:
        try:
            change(path, value)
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
    dram = commands.add_parser('dram', help='request a DRAM rate in MT/s or restore CPU tracking')
    dram.add_argument('speed', choices=DRAM_SPEEDS)
    for command in (trim, core, dram):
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
    elif args.command == 'dram':
        path, value = DRAM_RATE, 0 if args.speed == 'auto' else int(args.speed)
    else:
        path, value = VCORE, args.gear
    if args.seconds is None:
        change(path, value)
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
