#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the shared A55 and CCI supply at stock voltage or with one trim step."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import fcntl
import hashlib
import os
from pathlib import Path
import signal
import statistics
import sys
from threading import Barrier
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


def exercise(trim_uv, concurrent):
    cpu_tables = [table(name) for name in ('little', 'big')]
    cci_table = table('cci')
    by_handle = {cell(node, 'phandle'): rate for rate, node in cci_table.items()}
    rails = {read(path / 'name'): path / 'microvolts'
             for path in Path('/sys/class/regulator').glob('regulator.*')}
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
        big_uv = cell(nodes[1], 'opp-microvolt')
        require(number(POLICIES[1] / 'voltage_now_uv') == big_uv,
                f'Expected A77 rail at {big_uv} uV')
        for name, uv in [('vsram_proc2', rail), ('vsram_proc1', big_uv)]:
            require(100000 <= number(rails[name]) - uv <= 250000,
                    f'Unsafe {name} voltage gap')
        require(hashlib.sha256(pattern).digest() == digest, 'Memory pattern changed')
        print('CCI', freq // 1000000, 'MHz  trim', trim, 'request', vote, 'shared', rail, flush=True)
        if trim == trim_uv:
            visited.add(freq)

    with ExitStack() as cleanup:
        selected = list(map(min, cpu_tables))
        for cpu, rate in zip(POLICIES, selected):
            cleanup.callback(write, cpu / 'scaling_governor', 'schedutil')
            write(cpu / 'scaling_governor', 'userspace')
            write(cpu / 'scaling_setspeed', rate // 1000)
        if trim_uv:
            cleanup.callback(write, OFFSET, 0)
            selected[1] = 1526000000
            write(POLICIES[1] / 'scaling_setspeed', selected[1] // 1000)
            verify(selected, 0)
            write(OFFSET, trim_uv)
            verify(selected, trim_uv)
            write(OFFSET, 0)
            verify(selected, 0)
            selected[1] = min(cpu_tables[1])
            write(POLICIES[1] / 'scaling_setspeed', selected[1] // 1000)
            write(OFFSET, trim_uv)
        for index, cpu in enumerate(POLICIES):
            rates = sorted(cpu_tables[index])
            elapsed = []
            for rate in rates[1:] + rates[-2::-1]:
                selected[index] = rate
                start = time.perf_counter_ns()
                write(cpu / 'scaling_setspeed', rate // 1000)
                elapsed.append((time.perf_counter_ns() - start) / 1000)
                verify(selected, trim_uv)
                check_temperature()
            p95 = statistics.quantiles(elapsed, n=100, method='inclusive')[94]
            print(f'{cpu.name} {len(elapsed)} speed writes (us) '
                  f'median {statistics.median(elapsed):.0f} p95 {p95:.0f} max {max(elapsed):.0f}')
        require(visited == set(cci_table), 'Incomplete CCI coverage')
        if concurrent:
            rates = [sorted(opps) for opps in cpu_tables]
            start_pair = Barrier(2, timeout=2)

            def switch(cpu, rate):
                start_pair.wait()
                write(cpu / 'scaling_setspeed', rate // 1000)

            # Opposing and matching transitions exercise both shared-rail voters.
            with ThreadPoolExecutor(max_workers=2) as workers:
                for index in range(64):
                    check_temperature()
                    a = (index * 7) % 16
                    b = (index * 11 + 15) % 16 if index < 32 else a
                    selected = [rates[0][a], rates[1][b]]
                    list(workers.map(switch, POLICIES, selected))
                    verify(selected, 0)
            print('64 paired CPU requests passed.')
    require(number(OFFSET) == 0 and all(read(p / 'scaling_governor') == 'schedutil'
                                       for p in POLICIES), 'Failed to restore default settings')
    print('All 16 CCI operating points passed. Restored automatic CPU scaling and zero trim.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--stock', action='store_true', help='sweep CPU and CCI at stock voltages')
    mode.add_argument('--exercise', action='store_true',
                      help='temporarily take over CPU scaling and undervolt the CCI by 6.25 mV')
    parser.add_argument('--concurrent', action='store_true',
                        help='also issue paired CPU requests at stock voltage')
    args = parser.parse_args()
    if args.concurrent and not args.stock:
        parser.error('--concurrent requires --stock')
    require(os.geteuid() == 0 and b'oppo,cph2201' in (TREE / 'compatible').read_bytes().split(b'\0'),
            'Run as root on the CPH2201')
    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGALRM):
        signal.signal(sig, stop)
    fd = os.open(CPU, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        signal.alarm(30)
        exercise(-STEP if args.exercise else 0, args.concurrent)
    finally:
        signal.alarm(0)
        os.close(fd)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        sys.exit(f'CCI test failed ({exc})')
