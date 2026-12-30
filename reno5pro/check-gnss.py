#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the MT6885 GNSS read bounds and partial IRQ setup cleanup.

These tests use the actual callbacks with modeled kernel APIs. They cannot
verify connectivity firmware, received satellite signals or a position fix.
"""
from pathlib import Path
import os
import shlex
import subprocess

root = Path(__file__).resolve().parents[2]
work = root / '.work/fingerprint-gnss/gnss-check'
work.mkdir(parents=True, exist_ok=True)
source_root = root / 'linux-7.4/drivers/misc/mediatek/connectivity/gps/data_link'
device = (source_root / 'linux/gps_each_device.c').read_text()
irq = (source_root / 'linux/gps_dl_linux.c').read_text()
callbacks = device[device.index('static ssize_t gps_each_device_read('):
                   device.index('static ssize_t gps_each_device_write(')]
callbacks += irq[irq.index('int gps_dl_linux_irqs_register('):
                 irq.index('irqreturn_t gps_dl_linux_irq_dispatcher(')]
pre = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#define __user
#define min_t(type,a,b) ((type)(a)<(type)(b)?(type)(a):(type)(b))
#define GPS_DL_USE_THREADED_IRQ 1
#define GPS_DL_IRQ_TRIG_LEVEL_HIGH 1
#define GPS_DL_IRQ_TRIG_EDGE_RISING 2
#define IRQF_TRIGGER_HIGH 1
#define IRQF_TRIGGER_RISING 2
#define IRQF_ONESHOT 4
#define GPS_DL_IRQ_CTRL_FROM_THREAD 1
#define GPS_DSP_ST_RESET_DONE 1
#define DRW_ENTER 0
#define DRW_RETURN 1
#define GDL_LOGXI_DRW(...) ((void)0)
#define GDL_LOGXD_DRW(...) ((void)0)
#define GDL_LOGXW_DRW(...) ((void)0)
#define GDL_LOGE_INI(...) ((void)0)
#define GDL_LOGW_INI(...) ((void)0)
enum gps_dl_link_id_enum { GPS_DATA_LINK_ID0, GPS_DATA_LINK_ID1 };
struct gps_each_device {int index; unsigned char i_buf[2048];};
struct file {void *private_data;};
static struct {int pid;} task;
#define current (&task)
static unsigned int read_size, read_calls;
static int read_result, copy_error;
static int gps_dsp_state_get(int id) {(void)id; return 1;}
static void gps_each_link_rec_read(int id,int pid,size_t count,int event) {
 (void)id;(void)pid;(void)count;(void)event;
}
static int gps_each_link_read(int id,void *buf,unsigned int count) {
 (void)id; assert(count<=2048); read_size=count; read_calls++;
 if(read_result<0) return read_result;
 memset(buf,0x35,count); return (int)count;
}
static int copy_to_user(void *dst,const void *src,size_t count) {
 if(copy_error) return 1;
 memcpy(dst,src,count);
 return 0;
}
typedef int (*irq_handler_t)(int,void *);
struct gps_each_irq {
 struct {int index,trig_type; const char *name; irq_handler_t isr;} cfg;
 bool register_done; int reg_irq_id;
};
static int ids[7], active[7], fail_at, registrations, freed;
static int gps_dl_linux_irq_index_to_id(int i) {return ids[i];}
static int request_threaded_irq(int id,void *top,irq_handler_t fn,
 unsigned long flags,const char *name,void *cookie) {
 (void)top;(void)fn;(void)name;(void)cookie;
 int i=id-100; assert(i>=0 && i<7 && !active[i]);
 assert(flags&IRQF_ONESHOT);
 registrations++; if(i==fail_at) return -EIO; active[i]=1; return 0;
}
static void gps_dl_irq_mask(int id,int origin) {
 (void)origin; assert(active[id-100]);
}
static void free_irq(int id,void *cookie) {
 (void)cookie; assert(active[id-100]); active[id-100]=0; freed++;
}
int gps_dl_linux_irqs_unregister(struct gps_each_irq *p_irqs,int irq_num);
'''
post = r'''
static void initialize(struct gps_each_irq *irqs) {
 memset(irqs,0,7*sizeof(*irqs)); memset(active,0,sizeof(active));
 registrations=freed=0; fail_at=-1;
 for(int i=0;i<7;i++) {
  ids[i]=100+i; irqs[i].cfg.index=i;
  irqs[i].cfg.trig_type=(i&1)?GPS_DL_IRQ_TRIG_LEVEL_HIGH:GPS_DL_IRQ_TRIG_EDGE_RISING;
 }
}
int main(void) {
 struct gps_each_device dev={0}; struct file f={&dev}; unsigned int cases=0;
 unsigned char out[2048]; loff_t offset=0;
 for(size_t size=0;size<4096;size++) {
  read_calls=0; read_result=copy_error=0;
  int n=gps_each_device_read(&f,(char *)out,size,&offset);
  assert(n==(int)(size>2048?2048:size));
  assert(read_calls==(size?1u:0u));
  if(size) assert(read_size<=2048 && out[n-1]==0x35);
  cases++;
 }
 assert(gps_each_device_read(&f,(char *)out,SIZE_MAX,&offset)==2048); cases++;
 read_result=-EINTR; assert(gps_each_device_read(&f,(char *)out,1,&offset)==-EINTR); cases++;
 read_result=0; copy_error=1; assert(gps_each_device_read(&f,(char *)out,1,&offset)==-EFAULT); cases++;
 struct gps_each_irq irqs[7];
 for(int failure=0;failure<7;failure++) {
  initialize(irqs); fail_at=failure;
  assert(gps_dl_linux_irqs_register(irqs,7)==-EIO);
  assert(freed==failure && registrations==failure+1);
  for(int i=0;i<7;i++) assert(!active[i] && !irqs[i].register_done);
  cases++;
  initialize(irqs); ids[failure]=0;
  assert(gps_dl_linux_irqs_register(irqs,7)==-EINVAL);
  assert(freed==failure && registrations==failure); cases++;
  initialize(irqs); irqs[failure].cfg.trig_type=0;
  assert(gps_dl_linux_irqs_register(irqs,7)==-EINVAL);
  assert(freed==failure && registrations==failure); cases++;
 }
 initialize(irqs); assert(!gps_dl_linux_irqs_register(irqs,7));
 assert(!gps_dl_linux_irqs_unregister(irqs,7));
 assert(freed==7); cases++;
 assert(!gps_dl_linux_irqs_unregister(irqs,7)); assert(freed==7); cases++;
 printf("GNSS read and IRQ callbacks passed %u modeled cases\n",cases);
}
'''
source = work / 'gnss.c'
source.write_text(pre + callbacks + post)
binary = work / 'gnss'
command = [os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra',
           '-Werror', '-Wno-unused-parameter']
command += shlex.split(os.environ.get('CFLAGS', ''))
subprocess.run(command + [str(source), '-o', str(binary)], check=True)
subprocess.run([str(binary)], check=True)
