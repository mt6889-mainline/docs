#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the actual fingerprint power callbacks against failing resources.

This verifies reference accounting and sequencing. It does not exercise the
sensor, its trusted application, biometric matching or panel illumination.
"""
from pathlib import Path
import os
import shlex
import subprocess

root = Path(__file__).resolve().parents[2]
work = root / '.work/fingerprint-gnss/control-check'
work.mkdir(parents=True, exist_ok=True)
driver = (root / 'linux-7.4/drivers/misc/tee-fp.c').read_text()
callbacks = driver[driver.index('static void tee_fp_reset('):
                   driver.index('static irqreturn_t tee_fp_irq(')]
pre = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
struct tee_fp {
 void *vdd, *clks, *reset;
 unsigned int num_clks, reset_us, settle_us, reset_sequence;
 int irq;
 bool powered;
};
static int supply, clocks, irq_enabled, reset_asserted;
static int fail_enable, fail_clocks, fail_disable, calls;
static int regulator_enable(void *p) {
 (void)p; calls++;
 if (fail_enable) return -EIO;
 assert(!supply); supply=1; return 0;
}
static int regulator_disable(void *p) {
 (void)p; calls++; assert(supply);
 if (fail_disable) return -EIO;
 supply=0; return 0;
}
static int clk_bulk_prepare_enable(int n, void *p) {
 (void)n; (void)p; calls++; assert(supply && !clocks);
 if (fail_clocks) return -EIO;
 clocks=1; return 0;
}
static void clk_bulk_disable_unprepare(int n, void *p) {
 (void)n; (void)p; calls++; assert(clocks); clocks=0;
}
static void gpiod_set_value_cansleep(void *p, int value) {
 (void)p; calls++; reset_asserted=value;
}
static void usleep_range(unsigned int low, unsigned int high) {
 calls++; assert(supply && clocks && low && high>=low);
}
static void enable_irq(int irq) {
 (void)irq; calls++; assert(!irq_enabled && supply && clocks);
 irq_enabled=1;
}
static void disable_irq(int irq) {
 (void)irq; calls++; assert(irq_enabled); irq_enabled=0;
}
'''
post = r'''
static void initialize(struct tee_fp *fp) {
 *fp=(struct tee_fp){.reset_us=10000,.settle_us=5000,.num_clks=1};
 supply=clocks=irq_enabled=calls=0; reset_asserted=1;
 fail_enable=fail_clocks=fail_disable=0;
}
int main(void) {
 struct tee_fp fp; unsigned int cases=0;
 initialize(&fp);
 for (int i=0;i<1000;i++) {
  int n=calls; assert(!tee_fp_power_off(&fp)); assert(calls==n);
  assert(!tee_fp_power_on(&fp));
  assert(fp.powered && supply && clocks && irq_enabled && !reset_asserted);
  assert(fp.reset_sequence==(unsigned int)i+1);
  n=calls; assert(!tee_fp_power_on(&fp)); assert(calls==n);
  assert(!tee_fp_power_off(&fp));
  assert(!fp.powered && !supply && !clocks && !irq_enabled && reset_asserted);
  cases++;
 }
 initialize(&fp); fail_enable=1; assert(tee_fp_power_on(&fp)==-EIO);
 assert(!fp.powered && !supply && !clocks && !irq_enabled); cases++;
 initialize(&fp); fail_clocks=1; assert(tee_fp_power_on(&fp)==-EIO);
 assert(!fp.powered && !supply && !clocks && !irq_enabled); cases++;
 initialize(&fp); assert(!tee_fp_power_on(&fp)); fail_disable=1;
 assert(tee_fp_power_off(&fp)==-EIO);
 assert(fp.powered && supply && clocks && irq_enabled); cases++;
 fail_disable=0; assert(!tee_fp_power_off(&fp));
 assert(!fp.powered && !supply && !clocks && !irq_enabled); cases++;
 printf("Fingerprint power callbacks passed %u modeled cases\n",cases);
}
'''
source = work / 'control.c'
source.write_text(pre + callbacks + post)
binary = work / 'control'
command = [os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra',
           '-Werror']
command += shlex.split(os.environ.get('CFLAGS', ''))
subprocess.run(command + [str(source), '-o', str(binary)], check=True)
subprocess.run([str(binary)], check=True)
