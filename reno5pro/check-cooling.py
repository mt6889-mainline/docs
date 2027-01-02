#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Briefly lower passive trips to check cooling, preserving critical protection."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import signal
import time


def number(path):
    return int(path.read_text().strip())


@contextmanager
def lowered_trip(path, value):
    previous = number(path)
    if value >= previous:
        raise ValueError('test must only lower a passive threshold')
    try:
        path.write_text(str(value))
        if number(path) != value:
            raise RuntimeError('trip readback mismatch')
        yield
    finally:
        current = number(path)
        if current == value:
            path.write_text(str(previous))
        elif current != previous:
            raise RuntimeError('another writer changed the test trip, left untouched')
        if number(path) != previous:
            raise RuntimeError('passive trip restoration failed')


def wait_for(condition, seconds=8):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError('cooling state did not settle')
        time.sleep(0.1)


def zones(root):
    result = []
    for p in sorted(root.glob('thermal_zone*')):
        for kind in p.glob('trip_point_*_type'):
            if kind.read_text().strip() == 'passive':
                trip = int(kind.name.split('_')[2])
                links = [c for c in p.glob('cdev[0-9]*') if c.is_symlink()
                         and number(p / (c.name + '_trip_point')) == trip]
                if not links:
                    raise RuntimeError('unbound passive trip')
                result.append((p, kind.with_name(kind.name.removesuffix('_type') + '_temp'), links))
    if len(result) != 10:
        raise RuntimeError('expected eight CPU and two GPU passive zones')
    return result


def exercise():
    battery = Path('/sys/class/power_supply/bq28z610-0')
    if not 200 <= number(battery / 'temp') < 425:
        raise RuntimeError('let battery temperature settle below 42.5 C')
    if number(battery / 'capacity') < 25:
        raise RuntimeError('battery charge below test guard')
    if battery.joinpath('health').read_text().strip() != 'Good':
        raise RuntimeError('battery health flag is not Good')
    root = Path('/sys/class/thermal')
    critical = {p: number(p) for kind in root.glob('thermal_zone*/trip_point_*_type')
                if kind.read_text().strip() == 'critical'
                for p in [kind.with_name(kind.name.removesuffix('_type') + '_temp')]}
    if len(critical) != 17 or any(v != 105000 for v in critical.values()):
        raise RuntimeError('unexpected critical protection policy')
    tested = zones(root)
    for zone, trip, links in tested:
        if number(trip) != 80000:
            raise RuntimeError('passive threshold differs from stock board policy')
        temperature = number(zone / 'temp')
        if not 30000 <= temperature < 70000:
            raise RuntimeError('SoC temperature outside bounded test range')
        if any(number(c / 'cur_state') != 0 for c in links):
            raise RuntimeError('natural cooling active, defer this test')
        started = time.monotonic()
        value = temperature - 4000
        active = []
        try:
            with lowered_trip(trip, value):
                wait_for(lambda: all(number(c / 'cur_state') > 0 for c in links))
                active = [number(c / 'cur_state') for c in links]
                if any(number(p) != v for p, v in critical.items()):
                    raise RuntimeError('critical trip changed unexpectedly')
        finally:
            # Wait for the normal governor to release only this test vote.
            wait_for(lambda: all(number(c / 'cur_state') == 0 for c in links))
        print(json.dumps({'zone': (zone / 'type').read_text().strip(),
                          'test_trip_mc': value, 'cooling_states': active,
                          'restored_trip_mc': number(trip),
                          'elapsed_seconds': round(time.monotonic() - started, 3)}), flush=True)
    if any(number(p) != v for p, v in critical.items()):
        raise RuntimeError('critical protection changed')
    print(json.dumps({'passed': True, 'zones': len(tested), 'critical_trips_unchanged': 17}))


def interrupted(signum, frame):
    raise InterruptedError(f'interrupted by signal {signum}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise', action='store_true',
                        help='opt in to ten short passive-trip tests')
    args = parser.parse_args()
    if not args.exercise:
        parser.error('use --exercise after saving work and letting the phone cool')
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        exercise()
    except (OSError, ValueError, RuntimeError, TimeoutError, InterruptedError) as exc:
        parser.exit(1, f'FAIL {exc}\n')


if __name__ == '__main__':
    main()
