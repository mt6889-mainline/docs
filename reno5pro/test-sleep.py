#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the sleep counter reader with synthetic data on the host."""

import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    'check_sleep', Path(__file__).with_name('check-sleep.py'))
sleep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sleep)


class SleepCounters(unittest.TestCase):
    def test_interrupts(self):
        text = ('           CPU0       CPU1\n'
                ' 11: 1 2 GIC arch_timer\n'
                '327: 4 5 GIC ccif0-data\n'
                'IPI0: 10 11 Rescheduling interrupts\nErr: 0\n')
        self.assertEqual(sleep.interrupts(text),
                         {'11': (3, 'arch_timer'), '327': (9, 'ccif0-data')})

    def test_empty(self):
        self.assertEqual(sleep.interrupts(''), {})

    def test_elapsed_suspend(self):
        before = {'boot': 10, 'mono': 10,
                  'idle': {('cpu0', 'cpu-off-l'): 3},
                  'irq': {'11': (100, 'arch_timer'), '327': (2, 'ccif0-data')}}
        after = {'boot': 42, 'mono': 12,
                 'idle': {('cpu0', 'cpu-off-l'): 4},
                 'irq': {'11': (104, 'arch_timer'), '327': (3, 'ccif0-data')}}
        self.assertEqual(sleep.difference(before, after),
                         (32, 30, {('cpu0', 'cpu-off-l'): 1},
                          [(4, '11', 'arch_timer'), (1, '327', 'ccif0-data')]))

    def test_disappeared_cpu(self):
        before = {'boot': 0, 'mono': 0,
                  'idle': {('cpu7', 'cpu-off-b'): 5}, 'irq': {}}
        after = {'boot': 1, 'mono': 1, 'idle': {}, 'irq': {}}
        self.assertEqual(sleep.difference(before, after)[2], {})


if __name__ == '__main__':
    unittest.main()
