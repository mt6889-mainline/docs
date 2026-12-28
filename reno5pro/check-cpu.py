#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Watch CPH2201 CPU activity during startup without changing power settings."""

import argparse
import sys
import time
from pathlib import Path


CPU = Path('/sys/devices/system/cpu')
POLICIES = [CPU / f'cpufreq/policy{i}' for i in (0, 4)]
THERMAL = Path('/sys/class/thermal')


def read(path):
    return path.read_text().strip()


def check_capacity():
    """Check the scheduler's scale against the board and cpufreq policies."""
    peaks = [int(read(p / 'cpuinfo_max_freq')) for p in POLICIES]
    weights = [284 * peaks[0], 1024 * peaks[1]]
    for cluster, policy in enumerate(POLICIES):
        members = range(cluster * 4, cluster * 4 + 4)
        expected = weights[cluster] * 1024 // max(weights)
        if sorted(map(int, read(policy / 'related_cpus').split())) != list(members):
            sys.exit(f'Unexpected CPU membership in {policy.name}')
        for number in members:
            cpu = CPU / f'cpu{number}'
            group = read(cpu / 'topology/cluster_cpus_list')
            scale = int(read(cpu / 'cpu_capacity'))
            if group != f'{members.start}-{members.stop - 1}' or scale != expected:
                sys.exit(f'{cpu.name} reports cluster {group}, capacity {scale}. '
                         f'Expected {members.start}-{members.stop - 1} and {expected}.')
        print('#', policy.name, 'cluster', group, 'capacity', expected)


def timer_counts():
    for line in Path('/proc/interrupts').read_text().splitlines():
        if line.rstrip().endswith('arch_timer'):
            return list(map(int, line.split()[1:9]))
    sys.exit('Cannot find arch_timer in /proc/interrupts')


def sample(zones):
    if read(CPU / 'online') != '0-7':
        sys.exit('Expected CPUs 0 through 7 online')
    freq = [int(read(p / 'scaling_cur_freq')) for p in POLICIES]
    changes = [int(read(p / 'stats/total_trans')) for p in POLICIES]
    temps = [max(int(read(z)) for z in cluster) for cluster in zones]
    counts = [int(read(Path('/sys/kernel') / name))
              for name in ('rcu_stall_count', 'oops_count')]
    limits = [int(read(p / 'scaling_max_freq')) for p in POLICIES]
    ticks = timer_counts()
    print(read(Path('/proc/uptime')).split()[0], *freq, *changes, *temps,
          *counts, *limits, *ticks, flush=True)
    return ticks, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=75)
    parser.add_argument('--check-capacity', action='store_true',
                        help='validate the MT6885 CPU map and frequency-scaled capacities')
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error('Choose 1 to 600 seconds')
    if b'oppo,cph2201' not in Path('/proc/device-tree/compatible').read_bytes().split(b"\0"):
        sys.exit('Expected an OPPO CPH2201 device tree')
    if args.check_capacity:
        check_capacity()
    sensors = {read(z / 'type'): z / 'temp' for z in THERMAL.glob('thermal_zone*')}
    zones = [[sensors[f'{kind}-cpu{i}-thermal'] for i in range(4)]
             for kind in ('little', 'big')]
    for p in POLICIES:
        governor = read(p / 'scaling_governor')
        print('#', p.name, governor, 'latency_ns', read(p / 'cpuinfo_transition_latency'),
              'rate_limit_us', read(p / 'schedutil/rate_limit_us') if governor == 'schedutil' else '-')
    print('uptime_s little_kHz big_kHz little_trans big_trans little_mC big_mC stalls oops',
          'little_max_kHz big_max_kHz', *(f'timer{i}' for i in range(8)))
    start = time.monotonic()
    previous = None
    last_tick = [start] * 8
    for step in range(args.seconds * 4 + 1):
        time.sleep(max(0, start + step / 4 - time.monotonic()))
        ticks, counts = sample(zones)
        now = time.monotonic()
        if previous is not None:
            for i, count in enumerate(ticks):
                if count != previous[i]:
                    last_tick[i] = now
        if any(counts):
            if previous is not None:
                print('# Seconds since last observed timer change on CPUs 0-7',
                      *(f'{now - t:.2f}' for t in last_tick), flush=True)
            sys.exit('Kernel recorded a stall or oops this boot. Check the kernel journal.')
        previous = ticks
    quiet = [i for i, t in enumerate(last_tick) if t == start]
    if quiet:
        print('# No timer interrupts observed on CPUs', *quiet, '(idle CPUs may stop ticking)')


if __name__ == '__main__':
    main()
