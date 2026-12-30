#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the local opengps-mtk synthetic tests without installing pytest.

This check does not open GNSS devices, download assistance, load firmware or
record a location. Passing it does not establish MT6889 hardware support.
"""

import argparse
import importlib.util
import inspect
from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True


def main():
    project = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=project / 'opengps-mtk')
    args = parser.parse_args()
    tests = sorted((args.source.resolve() / 'tests').glob('test_*.py'))
    if not tests:
        parser.error('no opengps test modules found')

    suite = unittest.TestSuite()
    for path in tests:
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name, function in inspect.getmembers(module, inspect.isfunction):
            if not name.startswith('test_') or function.__module__ != module.__name__:
                continue
            if inspect.signature(function).parameters:
                parser.error(f'{path.name}/{name} needs pytest fixtures')
            suite.addTest(unittest.FunctionTestCase(
                function, description=f'{path.name}/{name}'))

    if not suite.countTestCases():
        parser.error('no opengps test functions found')
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
