# SPDX-License-Identifier: GPL-2.0-only
"""Run with python3 -m unittest discover -s docs-mt6889/reno5pro -p test_boot_checks.py."""
import gzip
import unittest

from boot_checks import require_droidloom_binder


def image(config):
    return b'ARMd' + b'IKCFG_ST' + gzip.compress(config, mtime=0) + b'IKCFG_ED' + bytes(16)


class BinderChecks(unittest.TestCase):
    config = (b'CONFIG_RUST=y\nCONFIG_ANDROID_BINDER_IPC_RUST=y\n'
              b'CONFIG_ANDROID_BINDER_DEVICES=""\n')

    def test_accept_binderfs_with_no_legacy_devices(self):
        require_droidloom_binder(image(self.config))

    def test_reject_rust_disabled(self):
        with self.assertRaisesRegex(ValueError, 'CONFIG_RUST=y'):
            require_droidloom_binder(image(self.config.replace(b'CONFIG_RUST=y',
                                                              b'# CONFIG_RUST is not set')))

    def test_reject_binder_missing(self):
        with self.assertRaisesRegex(ValueError, 'CONFIG_ANDROID_BINDER_IPC_RUST=y'):
            require_droidloom_binder(image(b'CONFIG_RUST=y\n'))

    def test_reject_duplicate_setting(self):
        with self.assertRaises(ValueError):
            require_droidloom_binder(image(self.config + b'CONFIG_RUST=y\n'))

    def test_reject_missing_configuration(self):
        with self.assertRaises(ValueError):
            require_droidloom_binder(b'ARMd')

    def test_reject_two_configurations(self):
        with self.assertRaises(ValueError):
            require_droidloom_binder(image(self.config) * 2)

    def test_reject_corrupt_gzip(self):
        with self.assertRaises(ValueError):
            require_droidloom_binder(b'IKCFG_STbrokenIKCFG_ED')

    def test_reject_truncated_gzip(self):
        with self.assertRaises(ValueError):
            require_droidloom_binder(image(self.config)[:-28])

    def test_reject_missing_end_marker(self):
        with self.assertRaises(ValueError):
            require_droidloom_binder(image(self.config).replace(b'IKCFG_ED', b'not-end!'))

    def test_bound_decompression(self):
        with self.assertRaisesRegex(ValueError, 'oversized'):
            require_droidloom_binder(image(self.config + bytes(1024 * 1024)))


if __name__ == '__main__':
    unittest.main()
