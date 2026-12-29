#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Compare the MT6885 top clock muxes against the local vendor source."""

import argparse
from pathlib import Path
import re
import sys


# Vendor names for sources that are modelled as factors or roots in Linux.
ALIASES = {
    'tck_26m_mx9_ck': 'clk26m',
    'clkrtc': 'clk32k',
    'f26m_d2': 'clk13m',
    'apupll_ck': 'apupll_d2',
    'tvdpll_mainpll_d2_ck': 'tvdpll_mainpll_d2_ck',
}
ALWAYS_ON = {
    'axi_sel', 'spm_sel', 'bus_aximem_sel', 'sspm_sel', 'dxcc_sel',
    'mcupm_sel', 'spmi_mst_sel', 'dvfsrc_sel',
}


def parse(path, vendor=False):
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', path.read_text(), flags=re.S)
    if vendor:
        # The vendor file contains an alternate table with all gates disabled.
        if not re.search(r'^#define\s+MT_CCF_MUX_DISABLE\s+0\b', text, re.M):
            raise ValueError('Unexpected vendor gate selection')
        text = re.sub(r'#if MT_CCF_MUX_DISABLE\b.*?#else', '', text, flags=re.S)
    constants = dict(re.findall(r'^#define\s+(\w+)\s+(0x[\da-fA-F]+|\d+)\b', text, re.M))
    arrays = {key: re.findall(r'"([^"\n]+)"', body) for key, body in
              re.findall(r'(\w+_parents)\[\]\s*=\s*\{([^}]*)\}', text, re.S)}
    result = {}
    for args in re.findall(r'\bMUX_(?:GATE_)?CLR_SET_UPD(?:_FLAGS)?\(([^)]+)\)', text):
        _, raw, array, *fields = [v.strip() for v in args.split(',')]
        name = raw.strip('"')
        flags = fields.pop() if fields[-1].startswith('CLK_') else ''
        if len(fields) == 7:
            fields.insert(5, '-1')
        if len(fields) != 8 or name in result or not arrays.get(array):
            raise ValueError(f'Unexpected mux declaration for {name} in {path}')
        registers = tuple(int(constants.get(v, v), 0) for v in fields)
        parents = arrays[array]
        if vendor:
            parents = [ALIASES.get(v, v.removesuffix('_ck')) for v in parents]
        result[name] = (registers, parents, flags)
    return result


def check(linux, reference):
    if len(linux) != 66 or linux.keys() != reference.keys():
        raise ValueError(f'Expected the same 66 muxes, mismatches {linux.keys() ^ reference.keys()}')
    errors = []
    for name, (fields, parents, flags) in linux.items():
        expected, sources, _ = reference[name]
        if name in ALWAYS_ON and expected[5] == -1 and 'CLK_IS_CRITICAL' in flags:
            # Vendor muxes omit the gate. Linux keeps these clocks running.
            expected = (*expected[:5], expected[3] + 7, *expected[6:])
        if fields != expected:
            errors.append(f'{name} fields {fields} differ from {expected}')
        if len(parents) != len(sources):
            errors.append(f'{name} has {len(parents)} parents, expected {len(sources)}')
        for index, (actual, target) in enumerate(zip(parents, sources)):
            if actual != target:
                errors.append(f'{name}[{index}] selects {actual}, expected {target}')
    if errors:
        raise ValueError('\n'.join(errors))
    count = sum(len(parents) for _, parents, _ in linux.values())
    print(f'Matched {len(linux)} top clock muxes and {count} parent selections.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--linux', type=Path, default=Path('linux-7.4'))
    parser.add_argument('--vendor', type=Path, default=Path('android_kernel_oppo_mt6889'))
    args = parser.parse_args()
    directory = Path('drivers/clk/mediatek')
    check(parse(args.linux / directory / 'clk-mt6893-topckgen.c'),
          parse(args.vendor / directory / 'clk-mt6885.c', vendor=True))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f'Clock comparison failed ({error})')
