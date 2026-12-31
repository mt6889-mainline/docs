#!/usr/bin/env python3
"""Check OV64B mode data and the matching receiver bounds without hardware."""
from fractions import Fraction
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
KERNEL = ROOT / "linux-7.4"
SOURCE = KERNEL / "drivers/media/i2c/ov64b.c"
VENDOR = ROOT / "android_kernel_oppo_mt6889/drivers/misc/mediatek/imgsensor/src/mt6885/camera_project/oppo6889/ov64b_mipi_raw/ov64b_Sensor_setting.h"


def table(text, name, vendor=False):
    body = re.search(r"\b" + name + r"\[\]\s*=\s*\{(.*?)\n\};", text, re.S)[1]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    body = re.sub(r"//[^\n]*", "", body)
    pattern = r"(0x[\da-fA-F]+)\s*,\s*(0x[\da-fA-F]+)" if vendor else r"CCI_REG8\((0x[\da-fA-F]+)\),\s*(0x[\da-fA-F]+)"
    return [(int(a, 16), int(v, 16)) for a, v in re.findall(pattern, body)]


def word(regs, address):
    return (regs[address] << 8) | regs[address + 1]


class ModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SOURCE.read_text()
        cls.pairs = table(cls.text, "ov64b_mode_9248x6936_regs")
        cls.regs = dict(cls.pairs)

    def test_full_resolution_is_a_real_sensor_mode(self):
        self.assertEqual((word(self.regs, 0x3808), word(self.regs, 0x380A)), (9248, 6936))
        self.assertEqual(9248 * 6936, 64_144_128)
        self.assertEqual((word(self.regs, 0x380C), word(self.regs, 0x380E)), (1008, 7618))
        self.assertNotIn(0x0100, self.regs)

    def test_virtual_horizontal_timing_preserves_the_line_period(self):
        block = re.search(r"\{\s*\.code = MEDIA_BUS_FMT_SRGGB10_1X10,\s*\.width = 9248,(.*?)\n\t\},", self.text, re.S)[1]
        hts = int(re.search(r"\.hts = (\d+)", block)[1])
        rate = int(re.search(r"\.pixel_rate = (\d+)", block)[1])
        self.assertEqual(Fraction(hts, rate), Fraction(1008, 115_200_000))
        self.assertGreaterEqual(hts, 9248)
        self.assertAlmostEqual(rate / hts / 7618, 15, delta=0.01)
        self.assertIn(".link_freq_index = 1", block)

    def test_receiver_and_dma_line_pitch_can_contain_the_frame(self):
        receiver = (KERNEL / "drivers/media/platform/mediatek/isp6s/camsv/mtk_camsv_hw.c").read_text()
        block = re.search(r"mt6885_camsv_conf = \{(.*?)\n\};", receiver, re.S)[1]
        self.assertIn(".max_width = 9248", block)
        self.assertIn(".max_height = 6936", block)
        self.assertLess(9248 * 2, 0xFFFF)

    def test_transmitter_pll_and_endpoint_frequency_match(self):
        normal = dict(table(self.text, "ov64b_mode_4624x3468_regs"))
        pll_ratio = Fraction(word(self.regs, 0x0304), word(normal, 0x0304))
        self.assertEqual(Fraction(849_600_000) * pll_ratio, 1_500_000_000)
        endpoint = (KERNEL / "arch/arm64/boot/dts/mediatek/mt6885-oppo-reno5pro-camera.dtsi").read_text()
        self.assertRegex(endpoint, r"link-frequencies = /bits/ 64 <849600000 1500000000>;")

    @unittest.skipUnless(VENDOR.is_file(), "optional local vendor source is absent")
    def test_full_mode_matches_the_board_vendor_register_sequence(self):
        vendor = table(VENDOR.read_text(encoding="latin1"), "addr_data_pair_custom3", vendor=True)
        # The mainline modes normalize the module orientation. The vendor
        # full-resolution table leaves these two flip bits in the opposite state.
        normalized = [(a, v ^ 4 if a in (0x3820, 0x3821) else v) for a, v in vendor]
        self.assertEqual(self.pairs, normalized)

    def test_full_readout_reports_its_distinct_bayer_phase(self):
        modes = re.search(r"ov64b_modes\[\] = \{(.*?)\n\};", self.text, re.S)[1]
        for width, code in ((4624, "SBGGR"), (2304, "SBGGR"), (9248, "SRGGB")):
            self.assertRegex(modes, rf"\.code = MEDIA_BUS_FMT_{code}10_1X10,\s*\.width = {width},")
        set_fmt = re.search(r"static int ov64b_set_fmt\b(.*?)\n\}", self.text, re.S)[1]
        self.assertIn("fmt->format.code = mode->code;", set_fmt)
        enum_size = re.search(r"static int ov64b_enum_frame_size\b(.*?)\n\}", self.text, re.S)[1]
        self.assertIn("mode->code != fse->code", enum_size)

    def test_readout_orientation_matches_the_working_modes(self):
        for name in ("ov64b_mode_4624x3468_regs", "ov64b_mode_2304x1296_regs"):
            mode = dict(table(self.text, name))
            for address in (0x3820, 0x3821):
                self.assertEqual(self.regs[address] & 4, mode[address] & 4)


if __name__ == "__main__":
    unittest.main()
