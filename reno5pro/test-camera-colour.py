#!/usr/bin/env python3
"""Synthetic layout and rejection tests for the stock camera colour importer."""
import importlib.util
from pathlib import Path
import struct
import math
import tomllib
import unittest

spec = importlib.util.spec_from_file_location('camera_colour', Path(__file__).with_name('import-camera-colour.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture():
    awb, ccm = [0] * 3604, [0] * 564
    awb[216:221] = [2300, 2850, 3750, 5100, 6500]
    sources = (0, 1, 2, 4, 5)
    axis = (-596, -447, -250, -140, 0)
    for index, source in enumerate(sources):
        awb[66 + source * 2] = axis[index] + 120
        awb[83 + source * 3:86 + source * 3] = [512 + 100 * index, 512, 1900 - 200 * index]
    awb[221:226] = axis
    ccm[0] = 5
    # Signed Q9 identity plus an off-diagonal pair, preserving neutral grey.
    for matrix in range(5):
        coefficients = (600, -100, 12, -20, 540, -8, 0, -200, 712)
        for row in range(3):
            a, b, c = coefficients[row * 3:row * 3 + 3]
            ccm[4 + matrix * 6 + row * 2] = (a & 8191) | ((b & 8191) << 16)
            ccm[5 + matrix * 6 + row * 2] = c & 8191
    return awb, ccm


def packed(words):
    return struct.pack('<' + 'i' * len(words), *words)


class ColourTests(unittest.TestCase):
    def test_installed_profile_anchors_preserve_neutral_grey(self):
        profiles = Path(__file__).resolve().parents[2] / "phonewave/devices/cph2201/boot/tail/braun"
        for sensor in ("ov64b", "imx615", "imx319", "ov02b10"):
            with self.subTest(sensor=sensor), (profiles / (sensor + ".toml")).open("rb") as file:
                profile = tomllib.load(file)
                self.assertEqual(len(profile["locus"]), 5)
                self.assertEqual(len(profile["ccm"]), 4)
                for point in profile["locus"]:
                    for key in ("ct", "rg", "bg"):
                        self.assertTrue(math.isfinite(point[key]) and point[key] > 0)
                for ccm in profile["ccm"]:
                    for row in (0, 3, 6):
                        self.assertAlmostEqual(sum(ccm["m"][row:row + 3]), 1, places=7)

    def test_signed_q9_rows_and_temperature_selection(self):
        awb, ccm = fixture()
        locus, matrices = module.colour(packed(awb), packed(ccm))
        self.assertEqual([ct for ct, _ in locus], [2300, 2850, 3750, 5100, 6500])
        self.assertEqual([ct for ct, _ in matrices], [2300, 2850, 3750, 6500])
        self.assertEqual(matrices[0][1][:3], [600 / 512, -100 / 512, 12 / 512])
        for _, matrix in matrices:
            self.assertTrue(all(sum(matrix[row:row + 3]) == 1 for row in (0, 3, 6)))

    def test_rejects_bad_layouts_and_non_neutral_matrices(self):
        for record, index, value in [('awb', 216, 2400), ('awb', 221, 0), ('awb', 83, 0),
                ('ccm', 0, 4), ('ccm', 4, 512), ('ccm', 5, 4095)]:
            awb, ccm = fixture()
            (awb if record == 'awb' else ccm)[index] = value
            with self.subTest(record=record, index=index), self.assertRaises(ValueError):
                module.colour(packed(awb), packed(ccm))

    def test_rejects_short_records(self):
        awb, ccm = fixture()
        with self.assertRaises(ValueError):
            module.colour(packed(awb)[:-4], packed(ccm))
        with self.assertRaises(ValueError):
            module.colour(packed(awb), packed(ccm)[:-4])


if __name__ == '__main__':
    unittest.main()
