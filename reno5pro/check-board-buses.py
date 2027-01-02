#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Audit MT6885 board buses without changing GPIOs or scanning I2C addresses."""

import argparse
import fcntl
from pathlib import Path
import re
import struct
import sys
import time


ADAPTERS = {
    0: ('11015000', (204, 205)),
    2: ('11d01000', (141, 142)),
    3: ('11cb0000', (160, 161)),
    4: ('11d02000', (139, 140)),
    5: ('11f00000', (202, 203)),
    6: ('11f01000', (200, 201)),
    7: ('11d03000', (124, 125)),
    8: ('11d04000', (122, 123)),
    9: ('11cb1000', (120, 121)),
}
CLIENTS = ('0-0048', '2-0036', '2-0050', '2-0072', '3-0035',
           '4-0010', '4-0037', '5-0034', '6-0034', '7-0055',
           '7-005c', '8-0010', '8-003d', '9-005a')
PROVIDERS = {
    'mtk_cmdq_mbox': ('10228000.mailbox', '10318000.mailbox'),
    'mtk-smi-common': ('1411f000.smi-common', '1f002000.smi-common'),
    'mtk-smi-larb-legacy': tuple(f'{address}.smi-larb' for address in
                               ('14118000', '14119000', '1600d000',
                                '1602e000', '17010000', '17810000',
                                '1a002000')),
}
PM_DEVICES = tuple(f'{address}.{kind}' for address, kind in (
    ('1600f000', 'clock-controller'), ('1602f000', 'clock-controller'),
    ('17000000', 'clock-controller'), ('17800000', 'clock-controller'),
    ('1600d000', 'smi-larb'), ('1602e000', 'smi-larb'),
    ('17010000', 'smi-larb'), ('17810000', 'smi-larb'),
    ('1a002000', 'smi-larb'),
))


def field_ranges(text, soc):
    result = {}
    pattern = (r'struct mtk_pin_field_calc\s+' + re.escape(soc) +
               r'_pin_(\w+)_range\[\]\s*=\s*\{(.*?)\};')
    for name, body in re.findall(pattern, text, re.S):
        fields = {}
        for kind, args in re.findall(
                r'\b(PIN_FIELD|PIN_FIELD_BASE|PINS_FIELD_BASE)\(([^)]+)\)', body):
            values = [int(value.strip(), 0) for value in args.split(',')]
            if kind == 'PIN_FIELD':
                values.insert(2, 0)
            start, end, base, address, stride, bit, width = values
            if start > end or width < 1 or width > 32:
                raise ValueError(f'invalid {name} field')
            for pin in range(start, end + 1):
                if pin in fields:
                    raise ValueError(f'duplicate {name} field for GPIO{pin}')
                offset = bit + (0 if kind == 'PINS_FIELD_BASE' else
                                (pin - start) * width)
                fields[pin] = (base, address + offset // 32 * stride,
                               offset % 32, width)
        if name in result or not fields:
            raise ValueError(f'missing or duplicate {name} range')
        result[name] = fields
    return result


def check_sources(kernel, vendor):
    directory = Path('drivers/pinctrl/mediatek')
    actual = field_ranges((kernel / directory / 'pinctrl-mt6893.c').read_text(),
                          'mt6893')
    expected = field_ranges((vendor / directory / 'pinctrl-mt6885.c').read_text(),
                            'mt6885')
    names = ('mode', 'dir', 'di', 'do', 'smt', 'ies', 'pu', 'pd',
             'drv', 'pupd', 'r0', 'r1')
    for name in names:
        if not actual.get(name) or actual[name] != expected.get(name):
            raise ValueError(f'{name} register fields differ from the MT6885 source')
    if actual.get('drv_adv') != expected.get('eh'):
        raise ValueError('advanced drive fields differ from the MT6885 source')
    count = sum(len(actual[name]) for name in names)
    count += len(actual['drv_adv'])
    print(f'PASS {len(names) + 1} pin register tables, {count} per-pin fields')
    functions = pin_functions((kernel / directory / 'pinctrl-mtk-mt6893.h').read_text())
    reference = pin_functions((vendor / directory / 'pinctrl-mtk-mt6885.h').read_text())
    if len(functions) != 227 or functions != reference:
        raise ValueError('pin functions or interrupt mapping differ from MT6885')
    print('PASS all 227 pin/function/interrupt definitions match MT6885')


def pin_functions(text):
    result = {}
    for number, body in re.findall(
            r'MTK_PIN\(\s*(\d+),\s*"GPIO\d+",(.*?)(?=\n\tMTK_PIN\(|\n\};)',
            text, re.S):
        functions = tuple((int(index), name) for index, name in re.findall(
            r'MTK_FUNCTION\((\d+),\s*"([^"]+)"\)', body))
        interrupt = re.search(r'MTK_EINT_FUNCTION\(([^)]+)\)', body)
        if not interrupt or int(number) in result:
            raise ValueError('invalid or duplicate pin definition')
        result[int(number)] = (interrupt.group(1).replace(' ', ''), functions)
    return result


def parse_pins(text):
    result = {}
    for pin, values in re.findall(r'^pin (\d+) .*? \d{3}: ([0-7][01]{3}\d{2}[01]{4})',
                                  text, re.M):
        if int(pin) in result:
            raise ValueError(f'duplicate GPIO{pin} readback')
        result[int(pin)] = {
            'mode': int(values[0]), 'direction': int(values[1]),
            'output': int(values[2]), 'input': int(values[3]),
            'drive': int(values[4:6]), 'schmitt': int(values[6]),
            'input_enable': int(values[7]), 'pull_enable': int(values[8]),
            'pull_up': int(values[9]),
        }
    return result


def check_clock_tree(text):
    clocks = re.findall(r'^\s*(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+',
                        text, re.M)
    if len(clocks) < 400:
        raise ValueError('incomplete board clock tree')
    for name, enabled, prepared, protected, rate in clocks:
        if int(enabled) and not int(rate):
            raise ValueError(f'enabled clock {name} has zero rate')
    active = sum(int(enabled) > 0 for _, enabled, _, _, _ in clocks)
    print(f'PASS {len(clocks)} registered clocks, {active} enabled with nonzero rates')


def check_gpio(device):
    with device.open('rb', buffering=0) as handle:
        chip = bytearray(68)
        fcntl.ioctl(handle, 0x8044B401, chip, True)
        name, label, lines = struct.unpack('32s32sI', chip)
        if lines != 227:
            raise ValueError(f'expected 220 physical and 7 interrupt-only lines, got {lines}')
        used = 0
        for offset in range(lines):
            info = bytearray(256)
            struct.pack_into('I', info, 64, offset)
            fcntl.ioctl(handle, 0xC100B405, info, True)
            actual, attributes, flags = struct.unpack_from('IIQ', info, 64)
            if actual != offset or attributes > 10:
                raise ValueError(f'invalid line information for GPIO{offset}')
            used += bool(flags & 1)
        print(f'PASS GPIO v2 information for {lines} lines, {used} claimed')


def check_live(root):
    p = lambda name: root / name.lstrip('/')
    debug = p('/sys/kernel/debug')
    pins = parse_pins((debug / 'pinctrl/10005000.pinctrl-pinctrl_paris/pins').read_text())
    if set(range(220)) - pins.keys():
        raise ValueError('missing physical GPIO readbacks')
    print('PASS mode, direction, level and electrical readback for 220 physical pins')
    check_gpio(p('/dev/gpiochip0'))
    for number, (address, pair) in ADAPTERS.items():
        adapter = p(f'/sys/bus/i2c/devices/i2c-{number}')
        if (adapter / 'name').read_text().strip() != 'i2c-mt65xx':
            raise ValueError(f'incorrect driver on I2C{number}')
        if address not in str(adapter.resolve()):
            raise ValueError(f'incorrect controller for I2C{number}')
        for pin in pair:
            if pins[pin]['mode'] != 1 or not pins[pin]['input_enable']:
                raise ValueError(f'I2C{number} GPIO{pin} is not an enabled I2C input')
    if p('/sys/bus/i2c/devices/i2c-1').exists():
        raise ValueError('AP I2C1 unexpectedly claims the sensor-hub bus')
    print('PASS nine AP I2C adapters and eighteen muxed input-enabled bus pins')
    for client in CLIENTS:
        if not (p(f'/sys/bus/i2c/devices/{client}') / 'driver').is_dir():
            raise ValueError(f'I2C client {client} has no bound driver')
    print(f'PASS {len(CLIENTS)} known board I2C clients are bound')
    for driver, devices in PROVIDERS.items():
        for device in devices:
            if not p(f'/sys/bus/platform/drivers/{driver}/{device}').is_dir():
                raise ValueError(f'{device} is not bound to {driver}')
    print('PASS both GCEs, both SMI commons and seven board SMI arbiters')
    deferred = (debug / 'devices_deferred').read_text().strip()
    if deferred:
        raise ValueError(f'deferred device probes remain ({len(deferred.splitlines())})')
    orphan = (debug / 'clk/clk_orphan_summary').read_text().splitlines()[3:]
    if any(line.strip() for line in orphan):
        raise ValueError('orphan clocks remain')
    print('PASS no deferred probes or orphan clocks')
    check_clock_tree((debug / 'clk/clk_summary').read_text())


def wait_status(power, expected):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if (power / 'runtime_status').read_text().strip() == expected:
            return
        time.sleep(0.02)
    raise ValueError(f'{power.parent.name} did not reach {expected}')


def cycle_pm(root, cycles):
    for device in PM_DEVICES:
        power = root / 'sys/bus/platform/devices' / device / 'power'
        control = (power / 'control').read_text().strip()
        initial = (power / 'runtime_status').read_text().strip()
        if control != 'auto' or initial != 'suspended':
            raise ValueError(f'{device} must be idle with automatic runtime PM')
        try:
            for _ in range(cycles):
                (power / 'control').write_text('on')
                wait_status(power, 'active')
                (power / 'control').write_text('auto')
                wait_status(power, 'suspended')
        finally:
            (power / 'control').write_text(control)
        print(f'PASS {device} resumed and suspended {cycles} times')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path)
    parser.add_argument('--vendor', type=Path)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--root', type=Path, default=Path('/'))
    parser.add_argument('--cycle-pm', type=int, default=0, metavar='COUNT',
                        help='cycle nine idle clock/SMI devices, maximum 100')
    args = parser.parse_args()
    if not (args.live or args.kernel or args.cycle_pm):
        parser.error('select --live, --kernel or --cycle-pm')
    if bool(args.kernel) != bool(args.vendor):
        parser.error('--kernel and --vendor must be supplied together')
    if not 0 <= args.cycle_pm <= 100:
        parser.error('--cycle-pm must be between zero and 100')
    try:
        if args.kernel:
            check_sources(args.kernel, args.vendor)
        if args.live:
            check_live(args.root)
        if args.cycle_pm:
            cycle_pm(args.root, args.cycle_pm)
    except (OSError, ValueError) as error:
        sys.exit(f'FAIL {error}')


if __name__ == '__main__':
    main()
