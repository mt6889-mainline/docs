# SPDX-License-Identifier: GPL-2.0-only
"""Checks for the kernel embedded in a Phonewave boot image."""
import zlib


CONFIG_START = b'IKCFG_ST'
CONFIG_END = b'IKCFG_ED'
CONFIG_LIMIT = 1024 * 1024


def require_droidloom_binder(image):
    """Require built-in Rust Binder in the image's own embedded configuration."""
    start = image.find(CONFIG_START)
    if start < 0 or image.find(CONFIG_START, start + len(CONFIG_START)) >= 0:
        raise ValueError('Expected one embedded kernel configuration')
    compressed = image[start + len(CONFIG_START):]
    stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        config = stream.decompress(compressed, CONFIG_LIMIT + 1)
    except zlib.error as error:
        raise ValueError('Invalid embedded kernel configuration') from error
    if len(config) > CONFIG_LIMIT or not stream.eof:
        raise ValueError('Truncated or oversized embedded kernel configuration')
    if not stream.unused_data.startswith(CONFIG_END):
        raise ValueError('Missing embedded kernel configuration end marker')
    lines = config.splitlines()
    for option in (b'CONFIG_RUST=y', b'CONFIG_ANDROID_BINDER_IPC_RUST=y'):
        if lines.count(option) != 1:
            raise ValueError('Phonewave needs ' + option.decode() +
                             ' for Droidloom. Rebuild with reno5pro-phonewave.config')
