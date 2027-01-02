#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile SMI sleep callbacks against a bounded hardware handshake model."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def extract(text, name):
    match = re.search(r'static int (?:__maybe_unused )?' + name + r'\(', text)
    if not match:
        raise ValueError(f'{name} is missing')
    opening = text.index('{', match.start())
    depth = 1
    end = opening + 1
    while depth:
        if text[end] == '{':
            depth += 1
        elif text[end] == '}':
            depth -= 1
        end += 1
    return text[match.start():end]


HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define SMI_LARB_SLP_CON 12
#define SMI_LARB_STAT 0
#define SLP_PROT_EN BIT(0)
#define SLP_PROT_RDY BIT(16)
#define __maybe_unused
#define dev_warn_ratelimited(...) ((void)0)
#define dev_notice(...) ((void)0)
#define pr_info(...) ((void)0)
#define pr_notice(...) ((void)0)
#define dev_get_drvdata(dev) ((dev)->larb)
#define atomic_read(value) (*(value))
#define atomic_dec(value) (--*(value))
#define raw_notifier_call_chain(...) ((void)0)
enum { log_config_bit };
static const unsigned int log_level;
struct device;
struct mtk_smi { int ref_count; struct device *dev; };
struct mtk_smi_larb_gen { void (*sleep_ctrl)(struct device *, bool); };
struct mtk_smi_larb {
    const struct mtk_smi_larb_gen *larb_gen;
    struct mtk_smi smi;
    unsigned char *base;
    int larbid;
    bool sleep_protection;
};
struct device { struct mtk_smi_larb *larb; };
static u32 registers[256];
static int reads, delay, stuck, gated, writes;
static void writel(u32 value, void *address)
{
    assert(address == (unsigned char *)registers + SMI_LARB_SLP_CON);
    registers[3] = (registers[3] & SLP_PROT_RDY) | (value & SLP_PROT_EN);
    reads = 0;
    writes++;
}
static u32 readl(void *address)
{
    if (address == (unsigned char *)registers + SMI_LARB_SLP_CON) {
        if (!stuck && ++reads >= delay) {
            registers[3] &= ~SLP_PROT_RDY;
            if (registers[3] & SLP_PROT_EN)
                registers[3] |= SLP_PROT_RDY;
        }
    }
    return *(u32 *)address;
}
#define readl_relaxed readl
#define readl_poll_timeout(address, value, condition, interval, timeout) ({ \
    int error = -ETIMEDOUT; \
    for (int attempt = 0; attempt < 100; attempt++) { \
        (value) = readl(address); \
        if (condition) { error = 0; break; } \
    } \
    error; \
})
static void mtk_smi_clk_disable(const struct mtk_smi *smi)
{
    assert(smi);
    gated++;
}

@SLEEP@

@SUSPEND@

int main(void)
{
    const struct mtk_smi_larb_gen gen = {0};
    struct mtk_smi_larb larb = { .larb_gen = &gen,
        .base = (unsigned char *)registers, .sleep_protection = true };
    struct device dev = { .larb = &larb };
    unsigned int checks = 0;

    larb.smi.dev = &dev;
    for (delay = 1; delay <= 100; delay++) {
        for (int busy = 0; busy < 2; busy++) {
            for (int initial = 0; initial < 2; initial++) {
                memset(registers, 0, sizeof(registers));
                registers[0] = busy;
                registers[3] = initial ? SLP_PROT_EN | SLP_PROT_RDY : 0;
                stuck = 0;
                assert(mtk_smi_larb_set_sleep(&larb, true) == 0);
                assert(registers[3] == (SLP_PROT_EN | SLP_PROT_RDY));
                assert(mtk_smi_larb_set_sleep(&larb, false) == 0);
                assert(registers[3] == 0 && registers[0] == (u32)busy);
                larb.smi.ref_count = 1;
                gated = 0;
                assert(mtk_smi_larb_suspend(&dev) == 0);
                assert(larb.smi.ref_count == 0 && gated == 1);
                assert(registers[3] == (SLP_PROT_EN | SLP_PROT_RDY));
                checks += 7;
            }
        }
    }
    for (int repeat = 0; repeat < 100; repeat++) {
        memset(registers, 0, sizeof(registers));
        registers[0] = 1;
        larb.smi.ref_count = 1;
        gated = 0;
        writes = 0;
        stuck = 1;
        assert(mtk_smi_larb_suspend(&dev) == -EBUSY);
        assert(larb.smi.ref_count == 1 && gated == 0);
        assert(registers[3] == 0 && writes == 2);
        registers[3] = SLP_PROT_EN | SLP_PROT_RDY;
        assert(mtk_smi_larb_set_sleep(&larb, false) == -EBUSY);
        assert(!(registers[3] & SLP_PROT_EN));
        checks += 5;
    }
    larb.sleep_protection = false;
    larb.smi.ref_count = 1;
    gated = 0;
    writes = 0;
    assert(mtk_smi_larb_suspend(&dev) == 0);
    assert(larb.smi.ref_count == 0 && gated == 1 && writes == 0);
    checks += 2;
    printf("PASS %u SMI sleep-protection checks, simulated acknowledgements\n", checks);
    return 0;
}
'''


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, default=root / 'linux-7.4')
    parser.add_argument('--build', type=Path, default=root / '.work/board-buses')
    parser.add_argument('--cc', default='cc')
    args = parser.parse_args()
    text = (args.kernel / 'drivers/memory/mtk-smi-downstream.c').read_text()
    code = HARNESS.replace('@SLEEP@', extract(text, 'mtk_smi_larb_set_sleep'))
    code = code.replace('@SUSPEND@', extract(text, 'mtk_smi_larb_suspend'))
    args.build.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='smi-sleep-', dir=args.build) as directory:
        source = Path(directory) / 'test.c'
        binary = Path(directory) / 'test'
        source.write_text(code)
        subprocess.run([args.cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        str(source), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    main()
