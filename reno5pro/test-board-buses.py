#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic tests for board bus auditing and temporary diagnostic staging."""

import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


DIRECTORY = Path(__file__).resolve().parent
WORKSPACE = DIRECTORY.parents[1]
BUILD = WORKSPACE / '.work/board-buses'
SPEC = importlib.util.spec_from_file_location(
    'board_buses', DIRECTORY / 'check-board-buses.py')
BOARD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOARD)
EXERCISE_SPEC = importlib.util.spec_from_file_location(
    'board_exercise', DIRECTORY / 'exercise-board-buses.py')
EXERCISE = importlib.util.module_from_spec(EXERCISE_SPEC)
EXERCISE_SPEC.loader.exec_module(EXERCISE)


class ParserTests(unittest.TestCase):
    def test_compressed_matches_expanded(self):
        compressed = '''static const struct mtk_pin_field_calc x_pin_mode_range[] = {
            PIN_FIELD(0, 15, 0x300, 0x10, 0, 4),
        };'''
        expanded = '''static const struct mtk_pin_field_calc x_pin_mode_range[] = {
            PIN_FIELD_BASE(0, 7, 0, 0x300, 0x10, 0, 4),
            PIN_FIELD_BASE(8, 15, 0, 0x310, 0x10, 0, 4),
        };'''
        self.assertEqual(BOARD.field_ranges(compressed, 'x'),
                         BOARD.field_ranges(expanded, 'x'))

    def test_shared_field(self):
        source = '''struct mtk_pin_field_calc x_pin_smt_range[] = {
            PINS_FIELD_BASE(2, 5, 3, 0x40, 0x10, 7, 1),
        };'''
        self.assertEqual(set(BOARD.field_ranges(source, 'x')['smt'].values()),
                         {(3, 0x40, 7, 1)})

    def test_overlap_rejected(self):
        source = '''struct mtk_pin_field_calc x_pin_smt_range[] = {
            PIN_FIELD(0, 3, 0x40, 0x10, 7, 1),
            PIN_FIELD(3, 5, 0x40, 0x10, 7, 1),
        };'''
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            BOARD.field_ranges(source, 'x')

    def test_empty_table_rejected(self):
        with self.assertRaisesRegex(ValueError, 'missing'):
            BOARD.field_ranges('struct mtk_pin_field_calc x_pin_smt_range[] = {};', 'x')

    def test_pin_values(self):
        text = 'pin 120 (GPIO120) 120:pinctrl_paris 120: 1001001111 (3)\n'
        result = BOARD.parse_pins(text)[120]
        self.assertEqual(result, dict(mode=1, direction=0, output=0, input=1,
                                      drive=0, schmitt=1, input_enable=1,
                                      pull_enable=1, pull_up=1))

    def test_duplicate_readback_rejected(self):
        text = 'pin 2 (GPIO2) 2:pinctrl_paris 002: 0001001111\n'
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            BOARD.parse_pins(text * 2)

    def test_virtual_pin_is_not_physical_readback(self):
        self.assertFalse(BOARD.parse_pins('pin 225 (GPIO225) interrupt only\n'))

    def test_function_and_interrupt_mapping(self):
        text = '''
	MTK_PIN(
		14, "GPIO14",
		MTK_EINT_FUNCTION(0, 14),
		DRV_GRP4,
		MTK_FUNCTION(0, "GPIO14"),
		MTK_FUNCTION(1, "SCL0")
	),
};'''
        self.assertEqual(BOARD.pin_functions(text),
                         {14: ('0,14', ((0, 'GPIO14'), (1, 'SCL0')))})

    def test_zero_rate_enabled_clock(self):
        text = ''.join(f'clk{i} 1 1 0 26000000 0 0 0 Y\n' for i in range(400))
        with contextlib.redirect_stdout(io.StringIO()):
            BOARD.check_clock_tree(text)
        with self.assertRaisesRegex(ValueError, 'zero rate'):
            BOARD.check_clock_tree(text.replace('clk1 1 1 0 26000000', 'clk1 1 1 0 0'))

    def test_incomplete_clock_tree(self):
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            BOARD.check_clock_tree('clk 1 1 0 26000000 0 0 0 Y\n')


class LiveFixtureTests(unittest.TestCase):
    def setUp(self):
        BUILD.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='buses-', dir=BUILD)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.pinfile = self.root / 'sys/kernel/debug/pinctrl/10005000.pinctrl-pinctrl_paris/pins'
        self.pinfile.parent.mkdir(parents=True)
        self.pinfile.write_text(''.join(
            f'pin {pin} (GPIO{pin}) {pin}:pinctrl_paris {pin:03d}: 1001001111\n'
            for pin in range(220)))
        for number, (address, _) in BOARD.ADAPTERS.items():
            target = self.root / f'sys/devices/{address}.i2c/i2c-{number}'
            target.mkdir(parents=True)
            (target / 'name').write_text('i2c-mt65xx\n')
            link = self.root / f'sys/bus/i2c/devices/i2c-{number}'
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target, target_is_directory=True)
        for client in BOARD.CLIENTS:
            (self.root / f'sys/bus/i2c/devices/{client}/driver').mkdir(parents=True)
        for driver, devices in BOARD.PROVIDERS.items():
            for device in devices:
                (self.root / f'sys/bus/platform/drivers/{driver}/{device}').mkdir(parents=True)
        debug = self.root / 'sys/kernel/debug'
        (debug / 'devices_deferred').write_text('')
        (debug / 'clk').mkdir()
        (debug / 'clk/clk_orphan_summary').write_text('header\nheader\n---\n')
        (debug / 'clk/clk_summary').write_text(''.join(
            f'clk{i} 1 1 0 26000000 0 0 0 Y\n' for i in range(400)))

    def check(self):
        with patch.object(BOARD, 'check_gpio'), contextlib.redirect_stdout(io.StringIO()):
            BOARD.check_live(self.root)

    def test_complete_board(self):
        self.check()

    def test_sensor_hub_bus_conflict(self):
        (self.root / 'sys/bus/i2c/devices/i2c-1').mkdir()
        with self.assertRaisesRegex(ValueError, 'sensor-hub'):
            self.check()

    def test_wrong_mux(self):
        self.pinfile.write_text(self.pinfile.read_text().replace(
            '120: 1001001111', '120: 0001001111'))
        with self.assertRaisesRegex(ValueError, 'GPIO120'):
            self.check()

    def test_unbound_client(self):
        (self.root / 'sys/bus/i2c/devices/7-0055/driver').rmdir()
        with self.assertRaisesRegex(ValueError, '7-0055'):
            self.check()

    def test_orphan_clock(self):
        path = self.root / 'sys/kernel/debug/clk/clk_orphan_summary'
        path.write_text(path.read_text() + 'missing_parent 0 0 0 0\n')
        with self.assertRaisesRegex(ValueError, 'orphan'):
            self.check()


class StagingTests(unittest.TestCase):
    def test_restores_success_and_failure(self):
        for code in (0, 7):
            with self.subTest(exit_code=code), tempfile.TemporaryDirectory(
                    prefix='stage-', dir=BUILD) as directory:
                root = Path(directory)
                makefile = root / 'drivers/misc/mediatek/cmdq/mailbox/Makefile'
                tree = root / 'arch/arm64/kernel/reno5pro-board.dts'
                for path in (makefile, tree):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('original\n')
                result = subprocess.run([sys.executable,
                    str(DIRECTORY / 'stage-board-test.py'), '--kernel', str(root),
                    '--', sys.executable, '-c', f'raise SystemExit({code})'], check=False)
                self.assertEqual(result.returncode, code)
                self.assertEqual(makefile.read_text(), 'original\n')
                self.assertEqual(tree.read_text(), 'original\n')
                self.assertFalse(makefile.with_name('mt6885-board-test.c').exists())


class CompletionTraceTests(unittest.TestCase):
    def text(self):
        return ''.join(f'worker-123 [004] 12.0: i2c_result: i2c-{number} n=2 ret=2\n'
                       for number in BOARD.ADAPTERS)

    def test_all_buses_complete(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(set(EXERCISE.trace_results(self.text())), set(BOARD.ADAPTERS))

    def test_short_transfer_rejected(self):
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            EXERCISE.trace_results(self.text().replace('i2c-9 n=2 ret=2',
                                                     'i2c-9 n=2 ret=1'))

    def test_missing_bus_rejected(self):
        with self.assertRaisesRegex(ValueError, 'missing'):
            EXERCISE.trace_results(self.text().replace('i2c-9 ', 'i2c-10 '))


class ArbiterReadbackTests(unittest.TestCase):
    def text(self):
        values = (('14118000', 0x370256), ('14119000', 0x370256),
                  ('1600d000', 0x300256), ('1602e000', 0x300256),
                  ('17010000', 0x300256), ('17810000', 0x300256),
                  ('1a002000', 0x370256))
        return ''.join(f'{address}.smi-larb status 0x0 config {config:#x} sw 0x1\n'
                       for address, config in values)

    def test_restored_configuration(self):
        with contextlib.redirect_stdout(io.StringIO()):
            EXERCISE.larb_results(self.text())

    def test_inaccessible_arbiter(self):
        with self.assertRaisesRegex(ValueError, '1602e000'):
            EXERCISE.larb_results(self.text().replace(
                '1602e000.smi-larb status 0x0 config 0x300256 sw 0x1',
                '1602e000.smi-larb status 0x0 config 0x0 sw 0x0'))

    def test_missing_arbiter(self):
        with self.assertRaisesRegex(ValueError, 'missing'):
            EXERCISE.larb_results(self.text().split('1a002000')[0])

    def test_duplicate_arbiter(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            EXERCISE.larb_results(self.text() + self.text())


if __name__ == '__main__':
    unittest.main()
