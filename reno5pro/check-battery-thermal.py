#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read MT6885 battery, thermal and elapsed power data without changing policy."""

import argparse
import json
import math
from pathlib import Path
import time


def text(path):
    return path.read_text().strip()


def integer(path):
    return int(text(path))


def supply(path):
    result = {}
    for line in text(path / 'uevent').splitlines():
        key, sep, value = line.partition('=')
        if sep and key.startswith('POWER_SUPPLY_'):
            key = key.removeprefix('POWER_SUPPLY_').lower()
            try:
                result[key] = int(value)
            except ValueError:
                result[key] = value
    return result


def snapshot(root=Path('/')):
    supplies = {}
    for p in sorted((root / 'sys/class/power_supply').glob('*')):
        data = supply(p)
        supplies[p.name] = data
    zones = {}
    for p in sorted((root / 'sys/class/thermal').glob('thermal_zone*')):
        trips = {}
        for kind in p.glob('trip_point_*_type'):
            prefix = kind.name.removesuffix('_type')
            trips[prefix] = {'type': text(kind),
                             'temp': integer(p / (prefix + '_temp')),
                             'hyst': integer(p / (prefix + '_hyst'))}
        devices = {}
        for link in p.glob('cdev[0-9]*'):
            if link.is_symlink():
                devices[link.name] = {'type': text(link / 'type'),
                                      'state': integer(link / 'cur_state'),
                                      'max_state': integer(link / 'max_state')}
        zones[p.name] = {'type': text(p / 'type'), 'temp': integer(p / 'temp'),
                         'trips': trips, 'cooling': devices}
    cpus = {}
    for p in sorted((root / 'sys/devices/system/cpu/cpufreq').glob('policy*')):
        cpus[p.name] = {name: integer(p / name) for name in
                        ('scaling_min_freq', 'scaling_max_freq', 'cpuinfo_max_freq')}
        cpus[p.name]['governor'] = text(p / 'scaling_governor')
    suspended = {}
    stats = root / 'sys/power/suspend_stats'
    for name in ('success', 'fail'):
        if (stats / name).is_file():
            suspended[name] = integer(stats / name)
    ambient = root / 'sys/module/panel_oppo_ana6705/parameters/ambient'
    sleep = root / 'sys/power/mem_sleep'
    return {'boot_seconds': time.clock_gettime(time.CLOCK_BOOTTIME),
            'awake_seconds': time.monotonic(), 'supplies': supplies,
            'zones': zones, 'cpus': cpus, 'suspend': suspended,
            'ambient': text(ambient) if ambient.is_file() else None,
            'mem_sleep': text(sleep) if sleep.is_file() else None}


def validate(row):
    errors = []

    def check(condition, message):
        if not condition:
            errors.append(message)

    batteries = [p for p in row['supplies'].values() if p.get('type') == 'Battery']
    check(len(batteries) == 1, 'expected one battery gauge')
    if len(batteries) == 1:
        p = batteries[0]
        check(p.get('present') == 1, 'battery absent')
        check(p.get('health') == 'Good', 'battery health flag is not Good')
        check(0 <= p.get('capacity', -1) <= 100, 'invalid battery percentage')
        check(5_000_000 <= p.get('voltage_now', 0) <= 9_000_000,
              'pack voltage outside the two-cell measurement range')
        check(-100 <= p.get('temp', -1000) <= 600, 'implausible battery temperature')
        check(0 < p.get('charge_full', 0) <= p.get('charge_full_design', 0),
              'invalid learned/design capacity')
        check(0 <= p.get('charge_now', -1) <= p.get('charge_full', 0) * 1.1,
              'remaining charge outside learned capacity')
    charger = row['supplies'].get('mp2650', {})
    check(bool(charger), 'MP2650 charger absent')
    check(charger.get('health') == 'Good', 'charger health flag is not Good')
    check(charger.get('online') in (0, 1), 'invalid charger input state')
    if charger.get('online'):
        check(3_500_000 <= charger.get('voltage_now', 0) <= 21_000_000,
              'invalid charger input voltage')
        check(0 <= charger.get('current_now', -1) <= 10_000_000,
              'invalid charger input current')
    check(len(row['zones']) == 18, 'expected seventeen SoC and one battery thermal zone')
    names = {p['type'] for p in row['zones'].values()}
    expected = {f'{cluster}-cpu{i}-thermal' for cluster in ('big', 'little')
                for i in range(4)} | {'gpu0-thermal', 'gpu1-thermal'}
    check(expected <= names, 'CPU or GPU thermal zone missing')
    for name, p in row['zones'].items():
        check(-10000 <= p['temp'] <= 125000, name + ' temperature outside sensor range')
        if p['type'].endswith('-thermal'):
            critical = [t for t in p['trips'].values() if t['type'] == 'critical']
            check(len(critical) == 1 and critical[0]['temp'] == 105000,
                  name + ' critical protection differs from board policy')
        if p['type'] in expected:
            passive = [t for t in p['trips'].values() if t['type'] == 'passive']
            check(len(passive) == 1 and passive[0]['temp'] == 80000,
                  name + ' passive protection differs from board policy')
            check(bool(p['cooling']), name + ' has no cooling binding')
        for c in p['cooling'].values():
            check(0 <= c['state'] <= c['max_state'], name + ' invalid cooling state')
    check(set(row['cpus']) == {'policy0', 'policy4'}, 'CPU frequency policy missing')
    for name, p in row['cpus'].items():
        check(0 < p['scaling_min_freq'] <= p['scaling_max_freq'] <= p['cpuinfo_max_freq'],
              name + ' invalid frequency limits')
    return errors


def summarize(rows):
    if not rows:
        raise ValueError('no samples')
    if any(not math.isfinite(r[key]) for r in rows
           for key in ('boot_seconds', 'awake_seconds')):
        raise ValueError('non-finite elapsed time')
    if any(b[key] < a[key] for a, b in zip(rows, rows[1:])
           for key in ('boot_seconds', 'awake_seconds')):
        raise ValueError('elapsed clocks decreased or log spans multiple boots')
    first, last = rows[0], rows[-1]
    seconds = last['boot_seconds'] - first['boot_seconds']
    asleep = max(0, seconds - (last['awake_seconds'] - first['awake_seconds']))
    result = {'samples': len(rows), 'elapsed_seconds': round(seconds, 3),
              'suspended_seconds': round(asleep, 3)}
    for name in ('success', 'fail'):
        if all(name in r.get('suspend', {}) for r in (first, last)):
            result['suspend_' + name + '_change'] = (
                last['suspend'][name] - first['suspend'][name])
    # The process is frozen during suspend. A change bracket can be much
    # wider than the requested interval, and is not an exact plug timestamp.
    result['input_change_brackets'] = [
        {'from_online': a['supplies'].get('mp2650', {}).get('online'),
         'to_online': b['supplies'].get('mp2650', {}).get('online'),
         'after_boot_seconds': a['boot_seconds'],
         'by_boot_seconds': b['boot_seconds']}
        for a, b in zip(rows, rows[1:])
        if a['supplies'].get('mp2650', {}).get('online') !=
        b['supplies'].get('mp2650', {}).get('online')]
    result['offline_samples'] = sum(
        r['supplies'].get('mp2650', {}).get('online') == 0 for r in rows)
    batteries = [[p for p in r['supplies'].values() if p.get('type') == 'Battery']
                 for r in rows]
    if not all(len(b) == 1 for b in batteries):
        result['power_measurement'] = 'unavailable without one gauge per sample'
        return result
    packs = [b[0] for b in batteries]
    result['battery_temp_c_range'] = [min(b['temp'] for b in packs) / 10,
                                      max(b['temp'] for b in packs) / 10]
    result['pack_current_ma_range'] = [min(b['current_now'] for b in packs) / 1000,
                                       max(b['current_now'] for b in packs) / 1000]
    learned, design = packs[-1]['charge_full'], packs[-1]['charge_full_design']
    result['gauge_learned_to_design_percent'] = round(100 * learned / design, 1)
    offline = all(r['supplies'].get('mp2650', {}).get('online') == 0 for r in rows)
    if not offline:
        result['power_measurement'] = 'USB input present, no standby drain estimate'
    elif seconds < 600:
        result['power_measurement'] = 'unplugged interval too short for coarse charge counter'
    else:
        consumed = packs[0]['charge_now'] - packs[-1]['charge_now']
        if consumed < 0:
            result['power_measurement'] = 'charge counter increased while input was absent'
            return result
        # Pack voltage already includes both series cells. Do not double charge.
        avg_uv = (packs[0]['voltage_now'] + packs[-1]['voltage_now']) / 2
        result['charge_consumed_mah'] = consumed / 1000
        result['approx_pack_energy_wh'] = round(consumed * avg_uv / 1e12, 6)
        result['approx_pack_power_w'] = round(consumed * avg_uv / 1e12 * 3600 / seconds, 4)
        result['power_measurement'] = ('charge-counter estimate including awake work, '
                                       'endpoint-average voltage, coarse gauge resolution')
    return result


def bounded_float(value):
    result = float(value)
    if not math.isfinite(result) or not 0 <= result <= 86400:
        raise argparse.ArgumentTypeError('use a finite value from 0 through 86400')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=bounded_float, default=0)
    parser.add_argument('--interval', type=bounded_float, default=5)
    parser.add_argument('--root', type=Path, default=Path('/'))
    parser.add_argument('--summarize', type=Path, metavar='JSONL',
                        help='summarize an existing log without reading sysfs')
    args = parser.parse_args()
    if args.summarize:
        try:
            with args.summarize.open() as stream:
                rows = [json.loads(line) for line in stream if line.strip()]
            rows = [row for row in rows if 'summary' not in row]
            print(json.dumps({'summary': summarize(rows)}, sort_keys=True))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.exit(1, f'FAIL could not summarize measurements — {exc}\n')
        return
    if args.interval < 0.2:
        parser.error('interval must be at least 0.2 seconds')
    rows, errors = [], []
    deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + args.seconds
    try:
        while True:
            row = snapshot(args.root)
            failures = validate(row)
            row['validation_errors'] = failures
            rows.append(row)
            errors.extend(failures)
            print(json.dumps(row, sort_keys=True), flush=True)
            remaining = deadline - time.clock_gettime(time.CLOCK_BOOTTIME)
            if remaining <= 0:
                break
            time.sleep(min(args.interval, remaining))
        print(json.dumps({'summary': summarize(rows)}, sort_keys=True))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f'FAIL could not complete measurements — {exc}\n')
    if errors:
        parser.exit(1, 'FAIL battery or thermal validation failed\n')


if __name__ == '__main__':
    main()
