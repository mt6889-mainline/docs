#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the opt-in board diagnostic with kernel-result-only I2C tracing."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import sys
import time


def result(device):
    words = (device / 'result').read_text().split()
    if len(words) % 2:
        raise ValueError('invalid diagnostic result')
    fields = {key: int(value, 0) for key, value in zip(words[::2], words[1::2])}
    if fields.get('result'):
        raise ValueError(f'{device.name} returned {fields["result"]}')
    return fields


def commands(device, batches, pause):
    start = result(device)['completed']
    for _ in range(batches):
        (device / 'run').write_text('100')
        time.sleep(pause)
    final = result(device)
    if final['completed'] - start != batches * 100:
        raise ValueError(f'{device.name} did not complete every packet')
    if final['bytes'] != 4096 or final['packet'] <= 4096:
        raise ValueError('the chained-buffer test geometry changed')
    print(f'PASS {device.name} completed {batches * 100} guarded packets, '
          f'{final["packet"]} command bytes each', flush=True)


def trace_results(text):
    counts = {}
    errors = []
    for adapter, messages, returned in re.findall(
            r'i2c_result: i2c-(\d+) n=(\d+) ret=(-?\d+)', text):
        number = int(adapter)
        counts[number] = counts.get(number, 0) + 1
        if int(messages) != int(returned):
            errors.append((number, int(messages), int(returned)))
    expected = {0, 2, 3, 4, 5, 6, 7, 8, 9}
    if expected - counts.keys():
        raise ValueError(f'missing I2C trace results for {sorted(expected - counts.keys())}')
    if errors:
        raise ValueError(f'{len(errors)} incomplete I2C transfers, first {errors[0]}')
    print('PASS I2C kernel completion counts ' +
          ' '.join(f'{number}={counts[number]}' for number in sorted(expected)), flush=True)
    return counts


def larb_results(text):
    expected = {
        '14118000': 0x370256, '14119000': 0x370256,
        '1600d000': 0x300256, '1602e000': 0x300256,
        '17010000': 0x300256, '17810000': 0x300256,
        '1a002000': 0x370256,
    }
    seen = set()
    for address, config, software in re.findall(
            r'^([0-9a-f]+)\.smi-larb .* config (0x[0-9a-f]+) sw (0x[0-9a-f]+)',
            text, re.M):
        if address in seen or address not in expected:
            raise ValueError(f'unexpected or duplicate arbiter {address}')
        if int(config, 0) != expected[address] or int(software, 0) != 1:
            raise ValueError(f'{address} configuration was not readable after resume')
        seen.add(address)
    if seen != expected.keys():
        raise ValueError('missing arbiter register results')
    print('PASS restored configuration readback on all seven SMI arbiters', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batches', type=int, default=20)
    parser.add_argument('--pause', type=float, default=0.1)
    parser.add_argument('--i2c-reads', type=int, default=100)
    parser.add_argument('--trace', action='store_true',
                        help='require tracefs mounted at /sys/kernel/tracing')
    args = parser.parse_args()
    if not 1 <= args.batches <= 100 or not 0 <= args.pause <= 1:
        parser.error('use 1 to 100 batches and a pause between zero and one second')
    if not 1 <= args.i2c_reads <= 100:
        parser.error('--i2c-reads must be between 1 and 100')
    if os.geteuid() != 0:
        parser.error('root is required by the opt-in diagnostic')
    devices = [Path('/sys/devices/platform') / f'cmdq-test-{name}' for name in ('d', 'm')]
    if not all((device / 'run').exists() for device in devices):
        parser.error('boot the opt-in board diagnostic first')
    instance = None
    messages = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK)
    os.lseek(messages, 0, os.SEEK_END)
    try:
        if args.trace:
            instance = Path('/sys/kernel/tracing/instances') / f'mt6885-board-{os.getpid()}'
            instance.mkdir()
            (instance / 'buffer_size_kb').write_text('1024')
            (instance / 'events/i2c/i2c_result/enable').write_text('1')
            (instance / 'tracing_on').write_text('1')
        larb_results((devices[0] / 'larbs').read_text())
        before = result(devices[0])['i2c']
        (devices[0] / 'i2c').write_text(str(args.i2c_reads))
        after = result(devices[0])['i2c']
        if after - before != args.i2c_reads * 9:
            raise ValueError('not every board I2C endpoint completed its read')
        print(f'PASS {after - before} reads across all nine AP I2C buses', flush=True)
        if instance:
            (instance / 'tracing_on').write_text('0')
            trace_results((instance / 'trace').read_text())
        with ThreadPoolExecutor(max_workers=2) as workers:
            tasks = [workers.submit(commands, device, args.batches, args.pause)
                     for device in devices]
            for task in tasks:
                task.result()
        failures = []
        while True:
            try:
                record = os.read(messages, 65536).decode(errors='replace')
            except BlockingIOError:
                break
            if re.search(r'mbox_disable when task running|sleep protection .*timed out|'
                         r'suspend but busy|ref count error|refcount_t:|'
                         r'RCU.*stall|rcu.*stall|BUG:|Oops:|IOMMU.*fault', record):
                failures.append(record.split(';', 1)[-1].strip())
        if failures:
            raise ValueError(f'{len(failures)} new kernel failures, first {failures[0]}')
        print('PASS no new CMDQ, SMI, reference-count or kernel-fault reports', flush=True)
    except (OSError, ValueError) as error:
        sys.exit(f'FAIL {error}')
    finally:
        os.close(messages)
        if instance and instance.exists():
            (instance / 'tracing_on').write_text('0')
            (instance / 'events/i2c/i2c_result/enable').write_text('0')
            instance.rmdir()


if __name__ == '__main__':
    main()
