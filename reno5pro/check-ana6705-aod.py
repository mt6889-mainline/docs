#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the ANA6705 panel callbacks on a mock DSI bus.

The physical panel must still be checked for brightness and refresh timing.
"""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
panel = (root / 'linux-7.4/drivers/gpu/drm/panel/panel-oppo-ana6705.c').read_text()
start = panel.index('static int ana6705_enter_aod(')
end = panel.index('static const struct drm_panel_funcs', start)
callbacks = panel[start:end].replace('#include "panel-oppo-ana6705-fp.h"', '')

mock = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

struct drm_panel { int unused; };
struct mipi_dsi_device { int dev; };
struct mipi_dsi_multi_context { struct mipi_dsi_device *dsi; int accum_err; };
struct mtk_panel_ext { int *params; };
struct ana6705_fp { int timeout; };
struct ana6705 {
    struct drm_panel panel;
    struct mipi_dsi_device *dsi;
    struct ana6705_fp *fp;
    int params[2], reset, bl;
    bool fp_active, fp_panel_on, in_aod;
};
static struct mipi_dsi_device device;
static struct ana6705_fp fp;
static struct ana6705 p = { .dsi=&device, .fp=&fp, .bl=723 };
static struct mtk_panel_ext ext = { .params=&p.params[0] };
static bool ambient;
static int system_state, count, fail, warnings, reset_count, delay_ms;
static uint8_t cmds[128], data[128];
#define SYSTEM_RUNNING 0
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,y) ((x)=(y))
#define min(x,y) ((x)<(y)?(x):(y))
static struct ana6705 *to_ana6705(struct drm_panel *panel) { assert(panel==&p.panel); return &p; }
static struct mtk_panel_ext *find_panel_ext(struct drm_panel *panel) { assert(panel==&p.panel); return &ext; }
#define cancel_delayed_work(t) (*(t)=0)
#define dev_warn(...) (++warnings)
#define msleep(ms) (delay_ms+=(ms))
#define gpiod_set_value_cansleep(pin,v) (++reset_count)
#define mipi_dsi_msleep(ctx,ms) do { if (!(ctx)->accum_err) msleep(ms); } while (0)
#define backlight_get_brightness(b) (b)
#define mipi_dsi_dcs_set_display_brightness_large(d,v) ((v)==723?0:-EINVAL)
static void write_seq(struct mipi_dsi_multi_context *ctx, const uint8_t *seq, size_t len) {
    if (ctx->accum_err) return;
    assert(count<128);
    cmds[count]=seq[0];
    data[count]=len>1 ? seq[1] : 0;
    if (++count==fail) ctx->accum_err=-EIO;
}
#define ana6705_seq(ctx, ...) write_seq(ctx,(uint8_t[]){__VA_ARGS__},sizeof((uint8_t[]){__VA_ARGS__}))
#define mipi_dsi_dcs_set_display_off_multi(ctx) ana6705_seq(ctx,0x28)
#define mipi_dsi_dcs_enter_sleep_mode_multi(ctx) ana6705_seq(ctx,0x10)
'''

cases = r'''
static void clear(void) {
    fail = count = delay_ms = reset_count = warnings = 0;
}
static void blank(void) {
    fp.timeout=1;
    assert(ana6705_unprepare(&p.panel)==0);
    assert(!p.fp_panel_on && !p.fp_active && !fp.timeout);
}
static void wake(void) {
    assert(ana6705_prepare(&p.panel)==0 && !p.in_aod);
    assert(ana6705_enable(&p.panel)==0 && p.fp_panel_on);
}
static void sleeping(void) {
    assert(!p.in_aod && count>=2 && cmds[count-2]==0x28 && cmds[count-1]==0x10);
}
int main(void) {
    clear(); blank(); sleeping(); clear(); wake(); assert(reset_count==3);
    ambient=true; system_state=1; clear(); blank(); sleeping(); wake();
    system_state=SYSTEM_RUNNING; p.fp_active=true; clear(); blank(); sleeping(); wake();
    for (int mode=0;mode<=1;mode++) {
        ext.params=&p.params[mode];
        for (int tick=0;tick<=1;tick++) {
            ambient=true; clear(); blank();
            assert(p.in_aod && count==16 && delay_ms==40);
            assert(cmds[7]==0x60 && data[7]==0 && cmds[12]==0x53 && data[12]==0x23);
            ambient=tick; clear(); wake();
            assert(count==14+3*mode && delay_ms==20+3*mode && !reset_count);
            assert(cmds[6]==0x53 && data[6]==0x28 && cmds[7]==0x60 && data[7]==0);
            if (mode) assert(cmds[14]==0x60 && data[14]==0x10);
            assert(cmds[count-1]==0x53 && data[count-1]==0x20);
        }
        for (int n=1;n<=16;n++) {
            clear(); fail=n; blank(); sleeping(); assert(warnings==1);
            clear(); wake(); assert(reset_count==3);
        }
        for (int n=1;n<=14+3*mode;n++) {
            clear(); blank(); assert(p.in_aod);
            clear(); fail=n; wake(); assert(warnings==1 && reset_count==3);
        }
    }
    puts("ANA6705 mock passed both refresh modes, clock updates, normal sleep, HBM and DSI failures");
}
'''

work = root / '.work'
work.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=work, prefix='ana6705-') as directory:
    source = Path(directory) / 'test.c'
    source.write_text(mock + callbacks + cases)
    binary = source.with_suffix('')
    command = [os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra', '-Werror']
    command += shlex.split(os.environ.get('CFLAGS', ''))
    subprocess.run(command + [str(source), '-o', str(binary)], check=True,
                   env={**os.environ, 'TMPDIR': directory})
    subprocess.run([binary], check=True)
