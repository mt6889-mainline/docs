#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host tests for battery units, drain exclusions and reversible cooling checks."""

import importlib.util
from pathlib import Path
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1] / '.work/power-sensors/tmp'
WORK.mkdir(parents=True, exist_ok=True)


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


power = load('check-battery-thermal')
cooling = load('check-cooling')
charge = load('check-charge-events')


def fixture():
    row = {'boot_seconds': 0, 'awake_seconds': 0, 'suspend': {},
           'supplies': {'battery': {'type': 'Battery', 'present': 1, 'health': 'Good',
                                    'capacity': 75, 'voltage_now': 8_000_000,
                                    'current_now': -100_000, 'temp': 350,
                                    'charge_full': 1_000_000, 'charge_full_design': 2_000_000,
                                    'charge_now': 750_000},
                        'mp2650': {'type': 'USB', 'online': 1, 'health': 'Good',
                                   'voltage_now': 5_000_000, 'current_now': 500_000}},
           'zones': {},
           'cpus': {p: {'scaling_min_freq': 500000, 'scaling_max_freq': 2000000,
                        'cpuinfo_max_freq': 2000000, 'governor': 'schedutil'}
                    for p in ('policy0', 'policy4')}}
    names = ([f'{c}-cpu{i}-thermal' for c in ('big', 'little') for i in range(4)]
             + ['gpu0-thermal', 'gpu1-thermal', 'vpu0-thermal', 'vpu1-thermal',
                'infra-thermal', 'cam-thermal', 'md0-thermal', 'md1-thermal', 'md2-thermal'])
    for i, name in enumerate(names):
        zone = {'type': name, 'temp': 45000,
                'trips': {'trip_point_1': {'type': 'critical', 'temp': 105000, 'hyst': 2000}},
                'cooling': {}}
        if i < 10:
            zone['trips']['trip_point_0'] = {'type': 'passive', 'temp': 80000, 'hyst': 2000}
            zone['cooling']['cdev0'] = {'type': 'test', 'state': 0, 'max_state': 15}
        row['zones'][f'thermal_zone{i}'] = zone
    row['zones']['thermal_zone17'] = {'type': 'battery', 'temp': 35000,
                                     'trips': {}, 'cooling': {}}
    return row


class BatteryThermalTest(unittest.TestCase):
    def test_netlink_supply_event(self):
        data = b'change@/devices/test\0POWER_SUPPLY_NAME=mp2650\0POWER_SUPPLY_STATUS=Charging\0'
        self.assertEqual(charge.event_fields(data),
                         {'POWER_SUPPLY_NAME': 'mp2650', 'POWER_SUPPLY_STATUS': 'Charging'})

    def test_unrelated_event(self):
        self.assertNotIn('POWER_SUPPLY_NAME', charge.event_fields(b'ACTION=change\0BAD\0'))

    def test_valid_fixture(self):
        self.assertEqual(power.validate(fixture()), [])

    def test_pack_is_two_cells(self):
        row = fixture()
        row['supplies']['battery']['voltage_now'] = 4_000_000
        self.assertTrue(any('two-cell' in x for x in power.validate(row)))

    def test_unplugged_voltage_adc_is_optional(self):
        row = fixture()
        charger = row['supplies']['mp2650']
        charger['online'] = 0
        del charger['voltage_now'], charger['current_now']
        self.assertEqual(power.validate(row), [])

    def test_zero_load_current_is_valid(self):
        row = fixture()
        row['supplies']['mp2650']['current_now'] = 0
        self.assertEqual(power.validate(row), [])

    def test_damaged_critical_policy_is_detected(self):
        row = fixture()
        row['zones']['thermal_zone0']['trips']['trip_point_1']['temp'] = 125000
        self.assertTrue(any('critical protection' in x for x in power.validate(row)))

    def test_missing_cooling_is_detected(self):
        row = fixture()
        row['zones']['thermal_zone0']['cooling'] = {}
        self.assertTrue(any('no cooling' in x for x in power.validate(row)))

    def test_invalid_battery_status(self):
        for key, value in [('capacity', 101), ('present', 0), ('health', 'Overheat'),
                           ('charge_full', 0), ('charge_now', -1)]:
            row = fixture()
            row['supplies']['battery'][key] = value
            self.assertTrue(power.validate(row), (key, value))

    def test_usb_input_excludes_standby(self):
        before, after = fixture(), fixture()
        after['boot_seconds'] = 1200
        after['awake_seconds'] = 10
        result = power.summarize([before, after])
        self.assertNotIn('approx_pack_power_w', result)
        self.assertEqual(result['suspended_seconds'], 1190)

    def test_charge_and_energy_are_not_doubled(self):
        before, after = fixture(), fixture()
        for r in (before, after):
            r['supplies']['mp2650']['online'] = 0
        after['boot_seconds'] = 3600
        after['awake_seconds'] = 60
        after['supplies']['battery']['charge_now'] -= 100_000
        result = power.summarize([before, after])
        self.assertEqual(result['charge_consumed_mah'], 100)
        self.assertEqual(result['approx_pack_energy_wh'], 0.8)
        self.assertEqual(result['approx_pack_power_w'], 0.8)

    def test_reconnected_endpoint_excludes_power_claim(self):
        before, sleeping, after = fixture(), fixture(), fixture()
        sleeping['boot_seconds'] = sleeping['awake_seconds'] = 30
        sleeping['supplies']['mp2650']['online'] = 0
        sleeping['suspend'] = {'success': 0, 'fail': 0}
        before['suspend'] = {'success': 0, 'fail': 0}
        after['boot_seconds'] = 1230
        after['awake_seconds'] = 60
        after['suspend'] = {'success': 1, 'fail': 0}
        result = power.summarize([before, sleeping, after])
        self.assertNotIn('approx_pack_power_w', result)
        self.assertEqual(result['offline_samples'], 1)
        self.assertEqual(result['suspended_seconds'], 1170)
        self.assertEqual(result['suspend_success_change'], 1)
        self.assertEqual(result['suspend_fail_change'], 0)
        brackets = result['input_change_brackets']
        self.assertEqual(len(brackets), 2)
        self.assertEqual(brackets[1]['after_boot_seconds'], 30)
        self.assertEqual(brackets[1]['by_boot_seconds'], 1230)
        self.assertEqual(brackets[1]['to_online'], 1)

    def test_increasing_offline_counter_has_no_power_claim(self):
        before, after = fixture(), fixture()
        for r in (before, after):
            r['supplies']['mp2650']['online'] = 0
        after['boot_seconds'] = 1200
        after['awake_seconds'] = 60
        after['supplies']['battery']['charge_now'] += 1000
        self.assertNotIn('approx_pack_power_w', power.summarize([before, after]))

    def test_logs_from_multiple_boots_are_rejected(self):
        before, after = fixture(), fixture()
        before['boot_seconds'] = 1200
        with self.assertRaisesRegex(ValueError, 'multiple boots'):
            power.summarize([before, after])

    def test_invalid_logged_clock_is_rejected(self):
        row = fixture()
        row['boot_seconds'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            power.summarize([row])

    def test_short_interval_has_no_power_claim(self):
        row = fixture()
        row['supplies']['mp2650']['online'] = 0
        self.assertNotIn('approx_pack_power_w', power.summarize([row]))

    def test_invalid_durations(self):
        for value in ('nan', 'inf', '-1', '86401'):
            with self.assertRaises(Exception):
                power.bounded_float(value)

    def test_supply_units_are_preserved(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            root = Path(directory)
            root.joinpath('uevent').write_text(
                'OTHER=x\nPOWER_SUPPLY_TYPE=Battery\nPOWER_SUPPLY_CURRENT_NOW=-120000\n')
            self.assertEqual(power.supply(root), {'type': 'Battery', 'current_now': -120000})

    def test_passive_restored_normally(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            path = Path(directory) / 'trip'
            path.write_text('80000')
            with cooling.lowered_trip(path, 40000):
                self.assertEqual(path.read_text(), '40000')
            self.assertEqual(path.read_text(), '80000')

    def test_passive_restored_on_interruption(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            path = Path(directory) / 'trip'
            path.write_text('80000')
            with self.assertRaises(InterruptedError):
                with cooling.lowered_trip(path, 40000):
                    raise InterruptedError('test')
            self.assertEqual(path.read_text(), '80000')

    def test_other_writer_is_preserved(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            path = Path(directory) / 'trip'
            path.write_text('80000')
            with self.assertRaises(RuntimeError):
                with cooling.lowered_trip(path, 40000):
                    path.write_text('75000')
            self.assertEqual(path.read_text(), '75000')

    def test_trip_cannot_be_raised(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            path = Path(directory) / 'trip'
            path.write_text('80000')
            with self.assertRaises(ValueError):
                with cooling.lowered_trip(path, 85000):
                    self.fail('unsafe test')
            self.assertEqual(path.read_text(), '80000')


if __name__ == '__main__':
    unittest.main()
