#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the kernel's MTU3 callbacks against mock hardware for regression tests."""

import argparse
import os
from pathlib import Path
import resource
import shlex
import subprocess
import tempfile


def function(source, name):
    position = source.index(name + '(')
    start = source.rfind('\n', 0, position) + 1
    brace = source.index('{', position)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end] + '\n'


def main():
    here = Path(__file__).resolve().parent
    workspace = here.parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, default=workspace / 'linux-7.4')
    parser.add_argument('--revision', help='test a committed revision')
    parser.add_argument('--sanitize', action='store_true',
                        help='enable address and undefined-behavior sanitizers')
    args = parser.parse_args()

    def source(name):
        name = 'drivers/usb/mtu3/' + name
        if args.revision:
            return subprocess.check_output(
                ['git', '-C', str(args.kernel), 'show',
                 args.revision + ':' + name], text=True)
        return (args.kernel / name).read_text()

    callbacks = []
    for filename, names in (
        ('mtu3_host.c', ('ssusb_host_setup', 'ssusb_host_role_switch')),
        ('mtu3_dr.c', ('ssusb_role_set_phy', 'ssusb_mode_sw_work',
                       'ssusb_role_sw_get')),
        ('mtu3_core.c', ('ssusb_gadget_suspend', 'ssusb_gadget_resume')),
    ):
        text = source(filename)
        callbacks.extend(function(text, name) for name in names)

    work = workspace / '.work/usb-disconnect-tests'
    work.mkdir(parents=True, exist_ok=True)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory(prefix='test-', dir=work) as directory:
        directory = Path(directory)
        fixture = directory / 'fixture.c'
        fixture.write_text(here.joinpath('test-mtu3-role.c').read_text())
        directory.joinpath('mtu3-callbacks.inc').write_text('\n'.join(callbacks))
        binary = directory / 'test'
        flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-g', '-O1']
        if args.sanitize:
            flags.append('-fsanitize=address,undefined')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + flags +
                       [str(fixture), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)])
        return 0 if result.returncode == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
