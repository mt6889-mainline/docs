#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Temporarily stage the private-memory CMDQ diagnostic for one build."""

import argparse
from pathlib import Path
import subprocess


NODES = '''
/* Temporary board diagnostics, omitted from release builds. */
/ {
    cmdq-test-d {
        compatible = "mediatek,mt6885-cmdq-test";
        mboxes = <&gce_d 8 1000 1>;
    };
    cmdq-test-m {
        compatible = "mediatek,mt6885-cmdq-test";
        mboxes = <&gce_m 8 1000 1>;
    };
};
'''


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, default=root / 'linux-7.4')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if command and command[0] == '--':
        command = command[1:]
    if not command:
        parser.error('supply the build command after --')
    directory = args.kernel / 'drivers/misc/mediatek/cmdq/mailbox'
    source = directory / 'mt6885-board-test.c'
    makefile = directory / 'Makefile'
    tree = args.kernel / 'arch/arm64/kernel/reno5pro-board.dts'
    if source.exists():
        parser.error(f'refusing to replace existing {source}')
    original = {path: path.read_bytes() for path in (makefile, tree)}
    if any(b'mt6885-board-test' in data or b'cmdq-test-' in data
           for data in original.values()):
        parser.error('diagnostic staging is already present')
    staged = {makefile: original[makefile] +
              b'\nobj-$(CONFIG_MTK_CMDQ_MBOX_EXT) += mt6885-board-test.o\n',
              tree: original[tree] + NODES.encode()}
    source_data = Path(__file__).with_name('cmdq-selftest.c').read_bytes()
    # Restore only the exact data staged here. Concurrent changes are retained.
    changed = []
    created = False
    try:
        with source.open('xb') as output:
            created = True
            output.write(source_data)
        for path, data in staged.items():
            changed.append(path)
            path.write_bytes(data)
        result = subprocess.run(command, check=False).returncode
    finally:
        for path in reversed(changed):
            if path.read_bytes() != staged[path]:
                raise RuntimeError(f'concurrent changes retained in {path}')
            path.write_bytes(original[path])
        if created:
            if source.read_bytes() != source_data:
                raise RuntimeError(f'concurrent changes retained in {source}')
            source.unlink()
    raise SystemExit(result)


if __name__ == '__main__':
    main()
