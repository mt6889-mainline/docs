#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the actual legacy SMI get helper with simulated runtime PM."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def extract_function(text, name):
    start = text.index(f'int {name}(')
    opening = text.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        if text[end] == '{':
            depth += 1
        elif text[end] == '}':
            depth -= 1
        end += 1
    return text[start:end]


HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>

struct mtk_smi_larb {
    struct { int ref_count; } smi;
    int larbid;
};
struct device { struct mtk_smi_larb *data; int usage; };
static int result, put_calls;
static const unsigned int log_level;
enum { log_config_bit };
#define unlikely(x) (x)
#define atomic_read(p) (*(p))
#define pr_info(...) ((void)0)
#define dev_notice(...) ((void)0)
#define dev_get_drvdata(dev) ((dev)->data)
static int pm_runtime_resume_and_get(struct device *dev)
{
    if (result >= 0)
        dev->usage++;
    return result;
}
#define pm_runtime_put_sync(dev) (++put_calls, --(dev)->usage)

@FUNCTION@

int main(void)
{
    struct mtk_smi_larb larb = {0};
    struct device dev = { .data = &larb };
    const int results[] = { -EIO, -11, -110, -517, 0, 1 };
    unsigned int checks = 0;

    assert(mtk_smi_larb_get(NULL) == -EINVAL);
    dev.data = NULL;
    assert(mtk_smi_larb_get(&dev) == -ENODEV);
    dev.data = &larb;
    checks += 2;
    for (unsigned int repeat = 0; repeat < 100; repeat++) {
        for (unsigned int i = 0; i < sizeof(results) / sizeof(*results); i++) {
            for (int initial = 0; initial < 3; initial++) {
                result = results[i];
                put_calls = 0;
                dev.usage = initial;
                assert(mtk_smi_larb_get(&dev) == (result < 0 ? result : 0));
                if (dev.usage != initial + (result >= 0) || put_calls) {
                    fprintf(stderr, "FAIL runtime result %d usage %d expected %d puts %d\n",
                            result, dev.usage, initial + (result >= 0), put_calls);
                    return 1;
                }
                checks += 2;
            }
        }
    }
    printf("PASS %u SMI runtime-reference checks, simulated callbacks\n", checks);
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
    source = args.kernel / 'drivers/memory/mtk-smi-downstream.c'
    function = extract_function(source.read_text(), 'mtk_smi_larb_get')
    args.build.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='smi-', dir=args.build) as directory:
        test = Path(directory) / 'test.c'
        binary = Path(directory) / 'test'
        test.write_text(HARNESS.replace('@FUNCTION@', function))
        subprocess.run([args.cc, '-std=c11', '-Wall', '-Wextra', '-Werror',
                        str(test), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    main()
