#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read sleep policy, CPU idle counters and wake interrupts on the phone."""

import argparse
import math
from pathlib import Path
import time


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def interrupts(text):
    lines = text.splitlines()
    if not lines:
        return {}
    count = len(lines[0].split())
    result = {}
    for line in lines[1:]:
        parts = line.split()
        if len(parts) <= count or not parts[0].rstrip(':').isdigit():
            continue
        values = parts[1:count + 1]
        if all(value.isdigit() for value in values):
            result[parts[0].rstrip(':')] = (sum(map(int, values)), parts[-1])
    return result


def snapshot():
    idle = {}
    for cpu in sorted(Path('/sys/devices/system/cpu').glob('cpu[0-9]*')):
        if not cpu.name[3:].isdigit():
            continue
        for state in sorted((cpu / 'cpuidle').glob('state*')):
            if read(state / 'disable') != '0':
                continue
            usage = read(state / 's2idle/usage')
            if usage is not None:
                idle[(cpu.name, read(state / 'name'))] = int(usage)
    return {
        'boot': time.clock_gettime(time.CLOCK_BOOTTIME),
        'mono': time.monotonic(),
        'idle': idle,
        'irq': interrupts(read('/proc/interrupts') or ''),
    }


def difference(before, after):
    seconds = after['boot'] - before['boot']
    asleep = max(0, seconds - (after['mono'] - before['mono']))
    entries = {key: value - before['idle'][key]
               for key, value in after['idle'].items() if key in before['idle']}
    changed = []
    for irq, (value, name) in after['irq'].items():
        if irq in before['irq']:
            delta = value - before['irq'][irq][0]
            if delta > 0:
                changed.append((delta, irq, name))
    return seconds, asleep, entries, sorted(changed, reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=float, default=0, metavar='SECONDS',
                        help='compare counters across this elapsed interval')
    args = parser.parse_args()
    if not math.isfinite(args.interval) or args.interval < 0:
        parser.error('interval must be finite and nonnegative')
    policy = read('/sys/power/mem_sleep')
    print('sleep policy', policy or 'unavailable')
    print('sleep test', read('/sys/power/pm_test') or 'unavailable')
    print('online CPUs', read('/sys/devices/system/cpu/online') or 'unavailable')
    print('panel ambient switch',
          read('/sys/module/panel_oppo_ana6705/parameters/ambient') or 'unavailable')
    for path in sorted(Path('/sys/class/drm').glob('card*-DSI-1/dpms')):
        print('display power', read(path) or 'unavailable')
    first = snapshot()
    print('enabled CPU states with s2idle counters', len(first['idle']))
    if not args.interval:
        return
    deadline = first['boot'] + args.interval
    while (remaining := deadline - time.clock_gettime(time.CLOCK_BOOTTIME)) > 0:
        time.sleep(min(1, remaining))
    seconds, asleep, entries, irqs = difference(first, snapshot())
    print(f'elapsed {seconds:.3f} seconds, timekeeping suspended {asleep:.3f} seconds')
    for (cpu, state), count in sorted(entries.items()):
        print(cpu, state, 's2idle entries', count)
    for count, irq, name in irqs[:12]:
        print('IRQ', irq, name, 'events', count)
    print('last wake IRQ', read('/sys/power/pm_wakeup_irq') or 'unavailable')
    print('Interrupt deltas include the awake portions before and after sleep.')
    print('These counters do not measure battery current or energy.')


if __name__ == '__main__':
    main()
