#!/usr/bin/env python3
"""Extract validated AWB references and CCM coefficients from stock tuning ELF.

Only the MT6885 14416-byte AWB and 2256-byte CCM layouts are accepted.
The input remains local. No executable code from the library is run.
"""
import argparse
import hashlib
from pathlib import Path
import struct


def unpack_words(data, count):
    if len(data) != count * 4:
        raise ValueError('unsupported tuning record size')
    return struct.unpack('<' + 'i' * count, data)


def colour(awb_data, ccm_data):
    awb = unpack_words(awb_data, 3604)
    ccm = unpack_words(ccm_data, 564)
    temperatures = awb[216:221]
    if temperatures != (2300, 2850, 3750, 5100, 6500):
        raise ValueError('unrecognized AWB temperature anchors')
    # Horizon, A, TL84, daylight-neutral, D65. CWF is an off-locus source.
    sources = (0, 1, 2, 4, 5)
    rotated_x = [awb[66 + 2 * source] for source in sources]
    if tuple(x - rotated_x[-1] for x in rotated_x) != awb[221:226]:
        raise ValueError('AWB source order disagrees with the CCT axis')
    gains = [awb[83 + 3 * source:86 + 3 * source] for source in sources]
    if any(not 128 <= value <= 4096 for gain in gains for value in gain):
        raise ValueError('invalid AWB gains')
    if ccm[0] != 5:
        raise ValueError('unrecognized CCM matrix count')
    matrices = []
    for index in range(5):
        matrix = []
        for row in range(3):
            packed, last = ccm[4 + index * 6 + row * 2:6 + index * 6 + row * 2]
            signed = lambda value: value - 8192 if value & 4096 else value
            matrix += [signed(packed & 8191), signed((packed >> 16) & 8191), signed(last & 8191)]
        if any(sum(matrix[row:row + 3]) != 512 for row in (0, 3, 6)):
            raise ValueError('CCM does not preserve neutral grey at Q9 unity')
        if any(not -2048 <= value <= 2048 for value in matrix):
            raise ValueError('CCM coefficient is outside the supported range')
        matrices.append([value / 512 for value in matrix])
    # Stock CCM anchors are Horizon, A, TL84, CWF, D65. Braun interpolates
    # along colour temperature, so retain the four unambiguous CCT nodes.
    return list(zip(temperatures, gains)), list(zip((2300, 2850, 3750, 6500),
        (matrices[index] for index in (0, 1, 2, 4))))


def record(elf, name, size):
    table = elf.get_section_by_name('.dynsym')
    found = table.get_symbol_by_name(name) if table else None
    if not found or len(found) != 1 or found[0]['st_size'] != size:
        raise ValueError('missing or unsupported tuning symbol ' + name)
    symbol = found[0]
    section = elf.get_section(symbol['st_shndx'])
    offset = symbol['st_value'] - section['sh_addr']
    data = section.data()
    if offset < 0 or offset + size > len(data):
        raise ValueError('tuning symbol exceeds its section')
    return data[offset:offset + size]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library', type=Path)
    parser.add_argument('prefix', help='stock symbol prefix, such as ov64bmipiraw')
    parser.add_argument('profile', type=Path, help='existing Braun device profile to extend')
    args = parser.parse_args()
    from elftools.elf.elffile import ELFFile
    with args.library.open('rb') as source:
        elf = ELFFile(source)
        if elf.elfclass != 32 or not elf.little_endian or elf['e_machine'] != 'EM_ARM':
            raise ValueError('expected a 32-bit little-endian ARM stock tuning library')
        locus, matrices = colour(record(elf, args.prefix + '_AWB_0000', 14416),
            record(elf, args.prefix + '_CCM_0000', 2256))
    old = args.profile.read_text()
    if '[[locus]]' in old or '[[ccm]]' in old:
        raise ValueError('profile already has colour data')
    lines = [old.rstrip(), '', '# Stock AWB and Q9 CCM anchors, extracted without executing the library.',
        '# Source SHA256 ' + hashlib.sha256(args.library.read_bytes()).hexdigest(),
        '# Lens shading and per-unit colour calibration are not included.']
    for temperature, (red, green, blue) in locus:
        lines += ['', '[[locus]]', f'ct = {temperature}.0',
            f'rg = {green / red:.9f}', f'bg = {green / blue:.9f}']
    for temperature, matrix in matrices:
        lines += ['', '[[ccm]]', f'ct = {temperature}.0',
            'm = [' + ', '.join(f'{value:.9f}' for value in matrix) + ']']
    args.profile.write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
