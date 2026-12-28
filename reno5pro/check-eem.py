#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check saved MT6885 EEM inputs offline without exposing the fuse values."""

import argparse
from pathlib import Path
import re
import struct
import subprocess
import sys


# Detector, domain, frequency base in MHz, design word, DC word and shift.
# The 2.6 GHz segment uses the L_HI design fields but the B_HI DC pair.
BANKS = (
    (0, 'little', 2000, 4, 14, 0),
    (1, 'big', 1750, 3, 14, 16),
    (2, 'cci', 1540, 7, 16, 16),
    (3, 'big', 2600, 5, 13, 0),
)
DOMAINS = {'CPU_L': 'little', 'CPU_BIG': 'big', 'CPU_CCI': 'cci'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def decode(dtc, path):
    return subprocess.check_output([dtc, '-q', '-I', 'dtb', '-O', 'dts', path], text=True)


def check_design(lk):
    cells = re.findall(r'\batag,devinfo = <([^>]+)>;', lk)
    require(len(cells) == 1, 'Expected one LK devinfo record')
    raw = b''.join(int(cell, 0).to_bytes(4, 'big') for cell in cells[0].split())
    require(len(raw) >= 69 * 4 and struct.unpack_from('<I', raw)[0] * 4 == len(raw) - 4,
            'Invalid devinfo length')
    words = struct.unpack_from('<18I', raw, 51 * 4)
    require(raw[31 * 4] == 0x10 and (words[5] >> 13) & 7 == 2,
            'Expected the 2.6 GHz segment with the high-bank remap')
    require(words[0] & 255, 'Missing programming flag')
    for bank, _, _, index, dc_index, shift in BANKS:
        design = words[index]
        dc = (words[dc_index] >> shift) & 0xffff
        fields = (design >> 16, design >> 24, design, dc, dc >> 8)
        require(design != 0xffffffff and dc != 0xffff and all(x & 255 for x in fields),
                f'Incomplete design or DC fields in bank {bank}')
    print('Found all four design and DC field sets with the high-bank remap.')


def board_table(board, domain):
    group = re.search(rf'\bopp-table-{domain} \{{(.*?)\n\t\}};', board, re.S)
    require(group, f'Missing {domain} table')
    rows = re.findall(r'opp-hz = <(\w+) (\w+)>;[^}]*?opp-microvolt = <(\w+)>;', group[1])
    return sorted([((int(hi, 0) << 32) | int(lo, 0), int(uv, 0)) for hi, lo, uv in rows],
                  reverse=True)


def check_tables(board, freq, status):
    tables = {name: [] for name in DOMAINS.values()}
    for line in freq.splitlines():
        match = re.fullmatch(r'\[CPU\]\[EEM\]\[DVFS\]\[(\w+)\]\[OPP(\d+)\] volt:(\d+), freq:(\d+)',
                             line.strip())
        require(match and match[1] in DOMAINS, 'Unknown frequency record')
        table = tables[DOMAINS[match[1]]]
        require(int(match[2]) == len(table), 'Missing or out-of-order OPP')
        table.append((int(match[4]) * 1000000, int(match[3])))
    for domain, table in tables.items():
        require(len(table) == 16 and table == board_table(board, domain),
                f'{domain} stock and board OPP tables differ')

    banks = {}
    for line in status.splitlines():
        match = re.fullmatch(r'bank = (\d+), feature:\d+, T\(-?\d+\) - \(([\d, ]+)\) - \(([\d, ]+)\)',
                             line.strip())
        require(match and int(match[1]) not in banks, 'Missing or duplicate bank record')
        banks[int(match[1])] = [[int(x) for x in group.split(',')] for group in match.groups()[1:]]
    require(sorted(banks) == [0, 1, 2, 3], 'Unexpected EEM bank set')
    for bank, domain, base, *_ in BANKS:
        volts, percentages = banks[bank]
        table = tables[domain]
        divisor = base * 1000000
        expected = [(hz * 100 + divisor - 1) // divisor for hz, _ in table]
        require(percentages == expected and len(volts) == 16, f'Invalid bank {bank} table')
        if bank == 3:
            # The stock status interface publishes the merged A77 results in bank 1.
            require(not any(volts), 'Unexpected separate high-bank voltages')
            continue
        require(volts == sorted(volts, reverse=True), f'Non-monotonic {domain} voltages')
        for value, (_, nominal) in zip(volts, table):
            uv = value * 10
            require(600000 <= uv <= nominal and uv % 6250 == 0, f'Invalid {domain} selector')
    print('Matched 48 board OPPs, 64 bank percentages and 48 merged stock voltage entries.')
    print('Offline comparison only. No voltage settings were applied.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, default=Path('.work/denial/kernel-build'))
    parser.add_argument('--capture', type=Path, default=Path('.work/device'))
    args = parser.parse_args()
    dtc = args.build / 'scripts/dtc/dtc'
    check_design(decode(dtc, args.capture / 'live.dtb'))
    board = decode(dtc, args.build / 'arch/arm64/kernel/reno5pro-board.dtb')
    check_tables(board, (args.capture / 'eem_freq').read_text(),
                 (args.capture / 'eem_status').read_text())


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'EEM input check failed ({exc})')
