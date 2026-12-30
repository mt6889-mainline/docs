#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the actual ANA6705 HBM and MediaTek submission callbacks with mocks.

Checks command bytes, waits, state restoration and timeout scheduling. This
cannot verify panel brightness, optical alignment or biometric capture.
"""
from pathlib import Path
import os
import shlex
import subprocess

root = Path(__file__).resolve().parents[2]
work = root / '.work/fingerprint-gnss/illumination-check'
work.mkdir(parents=True, exist_ok=True)
panel = (root / 'linux-7.4/drivers/gpu/drm/panel/panel-oppo-ana6705-fp.h').read_text()
dsi = (root / 'linux-7.4/drivers/gpu/drm/mediatek/mediatek_v2/mtk_dsi.c').read_text()
commands = panel[panel.index('static void ana6705_hbm_get('):
                 panel.index('static int ana6705_fp_off_locked(')]
submission = dsi[dsi.index('int mtk_dsi_panel_set_hbm('):
                 dsi.index('void mtk_dsi_send_switch_cmd(',
                           dsi.index('int mtk_dsi_panel_set_hbm('))]
timers = panel[panel.index('static int ana6705_fp_off_locked('):
               panel.index('static void ana6705_fp_timeout(')]
prefix = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define ARRAY_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define CMDQ_US_TO_TICK(x) ((x)*26)
#define CMDQ_GPR_R14 14
#define ANA6705_FP_TIMEOUT_MS 3000
#define CLIENT_DSI_CFG 0
#define DDP_NO_USE 99
#define DDP_FIRST_PATH 0
#define EVENT_STREAM_BLOCK 0
#define EVENT_CABC_EOF 1
#define EVENT_STREAM_DIRTY 2
#define IS_ERR_OR_NULL(x) (!(x) || (uintptr_t)(x) > (uintptr_t)-4096)
#define PTR_ERR(x) ((int)(intptr_t)(x))
struct drm_panel { int unused; };
struct mtk_dsi;
struct cmdq_client { void *chan; };
struct cmdq_pkt { int unused; };
struct backlight_device { unsigned int brightness; };
struct ana6705 {
 struct drm_panel panel;
 struct mipi_dsi_device *dsi;
 struct backlight_device *bl;
 bool fp_active, fp_panel_on;
};
static struct ana6705 p;
static struct ana6705 *to_ana6705(struct drm_panel *panel) {
 assert(panel == &p.panel); return &p;
}
static unsigned int ana6705_level(unsigned int level) {
 return level == 1 ? 2 : level > 2047 ? 2047 : level;
}
static unsigned int backlight_get_brightness(struct backlight_device *bl) {
 return bl->brightness;
}
typedef void (*dcs_write_gce)(struct mtk_dsi *, struct cmdq_pkt *, const void *, size_t);
static unsigned int commands_sent, sleeps, flushes, destroyed, waits;
static unsigned int clears, sets, locks, timer_sets, timer_ms;
static int fail_sleep, fail_flush, fail_create, fail_prepare;
static bool frame_mode, timer_pending, output_matches;
static unsigned char bytes[128];
static size_t used;
static void mipi_dsi_dcs_write_gce(struct mtk_dsi *d, struct cmdq_pkt *h,
                                 const void *buf, size_t len) {
 (void)d; (void)h; assert(used+len<=sizeof(bytes));
 memcpy(bytes+used,buf,len); used+=len; commands_sent++;
}
static int cmdq_pkt_sleep(void *h, unsigned int ticks, unsigned int reg) {
 (void)h; assert(ticks==520000 && reg==14); sleeps++;
 return (int)sleeps==fail_sleep ? -ENOMEM : 0;
}
'''
mock = r'''
struct mtk_panel_funcs {
 int (*hbm_set_cmdq)(struct drm_panel *, void *, dcs_write_gce, void *, bool);
 void (*hbm_get_state)(struct drm_panel *, bool *);
 void (*hbm_set_state)(struct drm_panel *, bool);
};
struct ext { const struct mtk_panel_funcs *funcs; };
struct mtk_drm_private { struct { int lock; } commit; };
struct device { void *dev_private; };
struct drm_crtc { struct device *dev; };
struct mtk_dsi {
 struct { struct drm_crtc *crtc; } encoder;
 struct ext *ext;
 struct drm_panel *panel;
 int ddp_comp;
};
struct mipi_dsi_host { const void *ops; };
struct mipi_dsi_device { struct mipi_dsi_host *host; };
struct mtk_drm_crtc {
 int lock, ddp_mode;
 bool enabled;
 struct { void *client[1]; unsigned int event[3]; } gce_obj;
};
static int mtk_dsi_ops;
static struct mtk_dsi d;
static struct mtk_drm_crtc c;
static struct cmdq_pkt packet;
static void mutex_lock(int *l) { assert(!*l); *l=1; locks++; }
static void mutex_unlock(int *l) { assert(*l); *l=0; locks--; }
static struct mtk_dsi *host_to_dsi(void *host) { (void)host; return &d; }
static struct mtk_drm_crtc *to_mtk_crtc(void *crtc) { (void)crtc; return &c; }
static int *mtk_ddp_comp_request_output(void *crtc) {
 (void)crtc; return output_matches ? &d.ddp_comp : NULL;
}
static void mtk_drm_idlemgr_kick(const char *fn, void *crtc, int v) {
 (void)fn; (void)crtc; (void)v; assert(locks==2);
}
static struct cmdq_pkt *cmdq_pkt_create(void *client) {
 (void)client;
 return fail_create ? (fail_create==1 ? NULL : (void *)(intptr_t)-ENOMEM) : &packet;
}
static bool mtk_crtc_is_frame_trigger_mode(void *crtc) { (void)crtc; return frame_mode; }
static void mtk_crtc_wait_frame_done(void *crtc, void *pkt, int path, int v) {
 (void)crtc; (void)pkt; (void)path; (void)v; waits++;
}
static void cmdq_pkt_clear_event(void *pkt, unsigned int event) {
 (void)pkt; assert(event==0 || event==2); clears++;
}
static void cmdq_pkt_wfe(void *pkt, unsigned int event) { (void)pkt; assert(event==1); }
static void cmdq_pkt_set_event(void *pkt, unsigned int event) {
 (void)pkt; assert(event==0 || event==1); sets++;
}
static void cmdq_set_event(void *chan, unsigned int event) {
 (void)chan; assert(event==0 || event==1); sets++;
}
static int cmdq_pkt_flush(void *pkt) { (void)pkt; flushes++; return fail_flush; }
static void cmdq_pkt_destroy(void *pkt) { (void)pkt; destroyed++; }
static int prepare(struct drm_panel *panel, void *dsi, dcs_write_gce cb,
                   void *pkt, bool en) {
 return fail_prepare ? -EINVAL : ana6705_hbm(panel,dsi,cb,pkt,en);
}
struct delayed_work { int unused; };
struct ana6705_fp { struct ana6705 *panel; struct delayed_work timeout; };
static int system_dfl_wq;
static unsigned int msecs_to_jiffies(unsigned int ms) { return ms; }
static void cancel_delayed_work(struct delayed_work *w) { (void)w; timer_pending=false; }
static void mod_delayed_work(void *q, struct delayed_work *w, unsigned int delay) {
 (void)q; (void)w; timer_pending=true; timer_ms=delay; timer_sets++;
}
'''.replace('static int system_dfl_wq;', 'static void *system_dfl_wq;')
checks = r'''
int main(void) {
 struct mtk_drm_private priv={0};
 struct device device={.dev_private=&priv};
 struct drm_crtc crtc={.dev=&device};
 struct mipi_dsi_host host={.ops=&mtk_dsi_ops};
 struct mipi_dsi_device mipi={.host=&host};
 struct mtk_panel_funcs funcs={prepare,ana6705_hbm_get,ana6705_hbm_state};
 struct ext ext={.funcs=&funcs};
 struct backlight_device bl={.brightness=755};
 struct ana6705_fp fp={.panel=&p};
 struct cmdq_client client={0};
 const unsigned char expected[]={
  0xf0,0x5a,0x5a,0xb0,5,0xb7,0x13,0xb0,1,0xb7,0x4c,0xf0,0xa5,0xa5,
  0xf0,0x5a,0x5a,0x53,0xe0,0x51,0xf,0xff,0xf0,0xa5,0xa5,
  0xf0,0x5a,0x5a,0xb0,1,0xb7,0x44,0xf0,0xa5,0xa5};
 p=(struct ana6705){.dsi=&mipi,.bl=&bl,.fp_panel_on=true};
 d=(struct mtk_dsi){.encoder={&crtc},.ext=&ext,.panel=&p.panel};
 c=(struct mtk_drm_crtc){.enabled=true,.gce_obj={.client={&client},.event={0,1,2}}};
 output_matches=frame_mode=true;
 assert(!ana6705_fp_on_locked(&fp));
 assert(p.fp_active && flushes==1 && sleeps==2 && commands_sent==14);
 assert(used==sizeof(expected) && !memcmp(bytes,expected,sizeof(expected)));
 assert(timer_pending && timer_ms==3000 && timer_sets==1 && !locks);
 assert(waits==1 && clears==2 && sets==2 && destroyed==1);
 assert(!ana6705_fp_on_locked(&fp)); assert(timer_sets==1 && flushes==1);
 used=0; bl.brightness=999;
 assert(!ana6705_fp_off_locked(&fp));
 assert(!p.fp_active && !timer_pending && used==5);
 assert(!memcmp(bytes,(unsigned char[]){0x53,0x20,0x51,3,0xe7},5));
 for (int i=1;i<=2;i++) {
  fail_create=i; assert(ana6705_fp_on_locked(&fp)==-ENOMEM);
  assert(!p.fp_active && !timer_pending && !locks);
 }
 fail_create=0; fail_prepare=1;
 assert(ana6705_fp_on_locked(&fp)==-EINVAL);
 assert(!p.fp_active && !timer_pending && !locks);
 fail_prepare=0; sleeps=0; fail_sleep=1;
 assert(ana6705_fp_on_locked(&fp)==-ENOMEM);
 assert(!p.fp_active && !timer_pending && !locks);
 fail_sleep=0; fail_flush=-ETIMEDOUT;
 assert(ana6705_fp_on_locked(&fp)==-ETIMEDOUT);
 assert(p.fp_active && timer_pending && timer_ms==250 && !locks);
 assert(ana6705_fp_off_locked(&fp)==-ETIMEDOUT);
 assert(p.fp_active && timer_pending && !locks);
 fail_flush=0; assert(!ana6705_fp_off_locked(&fp));
 assert(!p.fp_active && !timer_pending && !locks);
 c.enabled=false; assert(ana6705_fp_on_locked(&fp)==-EHOSTDOWN);
 c.enabled=true; output_matches=false;
 assert(ana6705_fp_on_locked(&fp)==-EHOSTDOWN);
 output_matches=true; bl.brightness=0;
 assert(ana6705_fp_on_locked(&fp)==-EHOSTDOWN);
 bl.brightness=999; p.fp_panel_on=false;
 assert(ana6705_fp_on_locked(&fp)==-EHOSTDOWN);
 p.fp_panel_on=true; d.ext=NULL;
 assert(ana6705_fp_on_locked(&fp)==-EOPNOTSUPP);
 d.ext=&ext; d.encoder.crtc=NULL;
 assert(ana6705_fp_on_locked(&fp)==-ENODEV);
 d.encoder.crtc=&crtc; host.ops=NULL;
 assert(ana6705_fp_on_locked(&fp)==-ENODEV);
 host.ops=&mtk_dsi_ops; frame_mode=false;
 for (int i=0;i<1000;i++) {
  used=sleeps=commands_sent=clears=sets=0;
  assert(!ana6705_fp_on_locked(&fp)); assert(p.fp_active);
  assert(!ana6705_fp_off_locked(&fp));
  assert(!p.fp_active && !locks && !timer_pending && !clears && !sets);
 }
 puts("ANA6705 command bytes, waits, failure recovery and 1000 HBM cycles passed");
}
'''
source = work / 'illumination.c'
source.write_text(prefix + commands + mock + submission + timers + checks)
binary = work / 'illumination'
command = [os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra', '-Werror']
command += shlex.split(os.environ.get('CFLAGS', ''))
subprocess.run(command + [str(source), '-o', str(binary)], check=True)
subprocess.run([str(binary)], check=True)
