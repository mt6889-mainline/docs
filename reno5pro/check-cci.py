#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the CPH2201 shared A55 and CCI supply with a one-step CCI trim."""

import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import os
from pathlib import Path
import signal
import sys
import time


TREE = Path('/proc/device-tree')
CPU = Path('/sys/devices/system/cpu/cpufreq')
POLICIES = [CPU / 'policy0', CPU / 'policy4']
CCI = Path('/sys/class/devfreq/cci')
DEVICE = CCI / 'device'
OFFSET = DEVICE / 'voltage_offset_uv'
STEP = 6250


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read(path):
    return path.read_text().strip()


def number(path):
    return int(read(path))


def write(path, value):
    path.write_text(f'{value}\n')


def cell(node, prop):
    return int.from_bytes((node / prop).read_bytes(), 'big')


def table(name):
    nodes = (TREE / f'opp-table-{name}').glob('opp-[0-9]*')
    opps = {cell(node, 'opp-hz'): node for node in nodes}
    require(len(opps) == 16, f'Unexpected {name} OPP table')
    return opps


def check_temperature():
    temps = Path('/sys/class/thermal').glob('thermal_zone*/temp')
    require(max(map(number, temps)) < 75000, 'SoC temperature too high')
    gauge = Path('/sys/class/power_supply/bq28z610-0')
    require(number(gauge / 'temp') < 430, 'Battery temperature too high')
    require(number(gauge / 'capacity') >= 6, 'Charge the phone first')


def stop(signum, frame):
    raise InterruptedError(f'signal {signum}')


def exercise():
    cpu_tables = [table(name) for name in ('little', 'big')]
    cci_table = table('cci')
    by_handle = {cell(node, 'phandle'): rate for rate, node in cci_table.items()}
    sram = next(path / 'microvolts' for path in Path('/sys/class/regulator').glob('regulator.*')
                if read(path / 'name') == 'vsram_proc2')
    check_temperature()
    require(number(OFFSET) == 0 and number(DEVICE / 'dram_rate_mts') == 0,
            'Reset the CCI and DRAM controls first')
    for cpu in POLICIES:
        require(read(cpu / 'scaling_governor') == 'schedutil' and
                number(cpu / 'voltage_offset_uv') == 0, 'Restore default CPU settings first')
    require(read(CCI / 'governor') == 'passive' and number(CCI / 'min_freq') == min(cci_table)
            and number(CCI / 'max_freq') == max(cci_table), 'Restore CCI defaults first')
    pattern = os.urandom(4 * 1024 * 1024)
    digest = hashlib.sha256(pattern).digest()
    visited = set()

    def verify(selected, trim):
        time.sleep(0.015)
        for cpu, rate in zip(POLICIES, selected):
            require(number(cpu / 'cpuinfo_cur_freq') == rate // 1000, 'CPU frequency mismatch')
        nodes = [opps[rate] for opps, rate in zip(cpu_tables, selected)]
        freq = max(by_handle[cell(node, 'required-opps')] for node in nodes)
        require(0 <= freq - number(CCI / 'cur_freq') <= 1587, 'CCI frequency mismatch')
        vote = max(650000, cell(cci_table[freq], 'opp-microvolt') + trim)
        rail = max(vote, cell(nodes[0], 'opp-microvolt'))
        require(number(OFFSET) == trim and number(DEVICE / 'voltage_vote_uv') == vote,
                f'Wrong CCI request at {freq} Hz')
        require(number(DEVICE / 'voltage_now_uv') == rail == number(POLICIES[0] / 'voltage_now_uv'),
                f'Expected shared rail at {rail} uV')
        require(100000 <= number(sram) - rail <= 250000, 'Unsafe SRAM voltage gap')
        require(hashlib.sha256(pattern).digest() == digest, 'Memory pattern changed')
        print('CCI', freq // 1000000, 'MHz  trim', trim, 'request', vote, 'shared', rail, flush=True)
        if trim:
            visited.add(freq)

    with ExitStack() as cleanup:
        selected = list(map(min, cpu_tables))
        for cpu, rate in zip(POLICIES, selected):
            cleanup.callback(write, cpu / 'scaling_governor', 'schedutil')
            write(cpu / 'scaling_governor', 'userspace')
            write(cpu / 'scaling_setspeed', rate // 1000)
        cleanup.callback(write, OFFSET, 0)
        selected[1] = 1526000000
        write(POLICIES[1] / 'scaling_setspeed', selected[1] // 1000)
        verify(selected, 0)
        write(OFFSET, -STEP)
        verify(selected, -STEP)
        write(OFFSET, 0)
        verify(selected, 0)
        selected[1] = min(cpu_tables[1])
        write(POLICIES[1] / 'scaling_setspeed', selected[1] // 1000)
        write(OFFSET, -STEP)
        for index, cpu in enumerate(POLICIES):
            rates = sorted(cpu_tables[index])
            for rate in rates + rates[::-1]:
                selected[index] = rate
                write(cpu / 'scaling_setspeed', rate // 1000)
                verify(selected, -STEP)
                check_temperature()
        require(visited == set(cci_table), 'Incomplete CCI coverage')
    require(number(OFFSET) == 0 and all(read(p / 'scaling_governor') == 'schedutil'
                                       for p in POLICIES), 'Failed to restore default settings')
    print('All 16 CCI operating points passed. Restored automatic CPU scaling and zero trim.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise', action='store_true', required=True,
                        help='temporarily take over CPU scaling and undervolt the CCI by 6.25 mV')
    parser.parse_args()
    require(os.geteuid() == 0 and b'oppo,cph2201' in (TREE / 'compatible').read_bytes().split(b'\0'),
            'Run as root on the CPH2201')
    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGALRM):
        signal.signal(sig, stop)
    fd = os.open(CPU, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        signal.alarm(30)
        exercise()
    finally:
        signal.alarm(0)
        os.close(fd)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        sys.exit(f'CCI test failed ({exc})')
