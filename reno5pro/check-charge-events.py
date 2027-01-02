#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check charger/gauge event latency with a short reversible charging pause."""

import argparse
import json
import os
from pathlib import Path
import select
import signal
import socket
import time


def read(path):
    return path.read_text().strip()


def event_fields(data):
    return dict(f.split('=', 1) for f in data.decode(errors='replace').split('\0')
                if '=' in f)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise', action='store_true')
    args = parser.parse_args()
    if not args.exercise:
        parser.error('use --exercise to opt in to a brief charging pause')

    def interrupted(signum, frame):
        raise InterruptedError(f'signal {signum}')

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    root = Path('/sys/class/power_supply')
    charger, battery = root / 'mp2650', root / 'bq28z610-0'
    control = battery / 'charge_behaviour'
    limits = ('input_current_limit', 'constant_charge_current', 'charge_term_current')
    baseline = {n: read(charger / n) for n in limits}
    if not (read(charger / 'online') == '1'
            and read(charger / 'status') == 'Charging'
            and read(battery / 'status') == 'Charging'
            and read(charger / 'health') == read(battery / 'health') == 'Good'
            and 200 <= int(read(battery / 'temp')) < 425
            and int(read(battery / 'capacity')) >= 25
            and '[auto]' in read(control)):
        parser.exit(1, 'FAIL preconditions for a short charging pause are not met\n')
    channel = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 15)
    channel.bind((os.getpid(), 1))
    channel.setblocking(False)
    names = {charger.name, battery.name}

    def measure(value, expected):
        # Unrelated uevents can arrive continuously. Bound the drain so
        # they cannot delay restoring automatic charging.
        drain_until = time.monotonic() + 0.05
        for _ in range(256):
            if time.monotonic() >= drain_until or not select.select([channel], [], [], 0)[0]:
                break
            channel.recv(65536)
        start = time.monotonic()
        control.write_text(value)
        events = {}
        sysfs_ms = None
        mismatches = 0
        while time.monotonic() - start < 2.2:
            pair = (read(charger / 'status'), read(battery / 'status'))
            mismatches += pair[0] != pair[1]
            if sysfs_ms is None and pair == (expected, expected):
                sysfs_ms = round((time.monotonic() - start) * 1000, 2)
            if select.select([channel], [], [], 0.025)[0]:
                message = event_fields(channel.recv(65536))
                name = message.get('POWER_SUPPLY_NAME')
                if (name in names and name not in events
                        and message.get('POWER_SUPPLY_STATUS') == expected):
                    events[name] = round((time.monotonic() - start) * 1000, 2)
        unchanged = {n: read(charger / n) for n in limits} == baseline
        passed = (sysfs_ms is not None and events.keys() == names
                  and max(events.values(), default=9999) < 2000
                  and mismatches == 0 and unchanged)
        result = {'request': value, 'sysfs_ms': sysfs_ms, 'events_ms': events,
                  'status_mismatches': mismatches, 'charge_limits_unchanged': unchanged,
                  'passed': passed}
        print(json.dumps(result), flush=True)
        return passed

    passed = False
    try:
        try:
            paused = measure('inhibit-charge', 'Not charging')
        finally:
            # Always issue auto even when the pause wrote successfully but
            # its readback or the measurement failed.
            resumed = measure('auto', 'Charging')
        passed = paused and resumed
    finally:
        control.write_text('auto')
        channel.close()
        if '[auto]' not in read(control):
            raise RuntimeError('charging did not return to automatic mode')
    if not passed:
        parser.exit(1, 'FAIL charge notification check\n')


if __name__ == '__main__':
    main()
