#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check MT6360 VCONN sequencing with the actual TCPCI caller and callbacks.

The register model checks ordering and error handling. It cannot establish
whether VCONN is responsible for a physical Type-C disconnect.
"""
from pathlib import Path
import os
import resource
import shlex
import signal
import subprocess

root = Path(__file__).resolve().parents[2]
work = root / '.work/usb-vconn-check'
work.mkdir(parents=True, exist_ok=True)
driver = (root / 'linux-7.4/drivers/usb/typec/tcpm/tcpci_mt6360.c').read_text()
core = (root / 'linux-7.4/drivers/usb/typec/tcpm/tcpci.c').read_text()
header = (root / 'linux-7.4/include/linux/usb/tcpci.h').read_text()
definitions = driver[driver.index('#define MT6360_REG_PHYCTRL1'):driver.index('struct mt6360_tcpc_info {')]
definitions += '\n'.join(line for line in header.splitlines()
                         if line.startswith('#define TCPC_POWER_CTRL'))
callbacks = driver[driver.index('static int mt6360_tcpc_clear_vconn_protection('):
                   driver.index('static int mt6360_tcpc_init(')]
caller = core[core.index('static int tcpci_set_vconn('):
              core.index('static int tcpci_enable_auto_vbus_discharge(')]
pre = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
#define BIT(n) (1U << (n))
#define GENMASK(h,l) (((1U << ((h)-(l)+1))-1) << (l))
struct regmap {unsigned int regs[256]; int ops,fail; bool persistent;};
struct tcpci;
struct tcpci_data {struct regmap *regmap; int (*set_vconn)(struct tcpci *,struct tcpci_data *,bool);};
struct tcpci {struct regmap *regmap; struct tcpci_data *data;};
struct tcpc_dev {struct tcpci *tcpci;};
static struct regmap map;
static struct tcpci_data data;
static struct tcpci tcpci;
static struct tcpc_dev tcpc;
static struct tcpci *tcpc_to_tcpci(struct tcpc_dev *p) {return p->tcpci;}
static bool failed(struct regmap *m) {m->ops++;return m->fail && (m->ops==m->fail || (m->persistent && m->ops>=m->fail));}
static int regmap_read(struct regmap *m,int r,unsigned int *v) {if(failed(m))return -EIO;*v=m->regs[r];return 0;}
static int regmap_update_bits(struct regmap *m,int r,unsigned int mask,unsigned int value) {
 if(failed(m))return -EIO;
 unsigned int v=(m->regs[r]&~mask)|(value&mask);
 if(r==0x1c && (v&1)) {assert((m->regs[0xe2]&0x18)==0x18);assert(m->regs[0xe3]&0x80);assert(!(m->regs[0x9b]&8));assert(!(m->regs[0x9c]&0x17));}
 if(((r==0xe2 && (mask&0x18) && (v&0x18)!=0x18) || (r==0xe3 && (mask&0x80) && !(v&0x80))))assert(!(m->regs[0x1c]&1));
 m->regs[r]=v;return 0;
}
static int regmap_set_bits(struct regmap *m,int r,unsigned int mask) {return regmap_update_bits(m,r,mask,mask);}
static int regmap_clear_bits(struct regmap *m,int r,unsigned int mask) {return regmap_update_bits(m,r,mask,0);}
static void usleep_range(int min,int max) {assert(min>=20 && max>=min);assert((map.regs[0xe2]&0x18)==0x18 && (map.regs[0xe3]&0x80));}
'''
post = r'''
static void reset(unsigned int seed) {
 map=(struct regmap){0};map.regs[0xe2]=seed&~0x18;map.regs[0xe3]=(255-seed)&~0x80;map.regs[0x1c]=0x68;
 data=(struct tcpci_data){.regmap=&map,
#ifndef BASELINE
 .set_vconn=mt6360_tcpc_set_vconn,
#endif
 };tcpci=(struct tcpci){&map,&data};tcpc.tcpci=&tcpci;
}
static void assert_off(void) {assert(!(map.regs[0x1c]&1));assert(!(map.regs[0xe2]&0x18));assert(!(map.regs[0xe3]&0x80));}
int main(void) {
 int cases=0;
#ifdef BASELINE
 reset(0);return tcpci_set_vconn(&tcpc,true);
#endif
 for(unsigned int seed=0;seed<256;seed++) {
  reset(seed);assert(!tcpci_set_vconn(&tcpc,true));assert(map.regs[0x1c]==0x69);
  assert(!tcpci_set_vconn(&tcpc,false));assert_off();
  assert(map.regs[0xe2]==(seed&~0x18));assert(map.regs[0xe3]==((255-seed)&~0x80));assert(map.regs[0x1c]==0x68);cases++;
 }
 for(unsigned int f1=0;f1<256;f1++)for(unsigned int f2=0;f2<256;f2++) {
  reset(0);map.regs[0x9b]=f1;map.regs[0x9c]=f2;
  int rc=tcpci_set_vconn(&tcpc,true);
  assert((rc==0)==(!(f1&8) && !(f2&0x17)));
  assert(!tcpci_set_vconn(&tcpc,false));assert_off();cases++;
 }
 for(int persistent=0;persistent<2;persistent++)for(int f=1;f<=16;f++) {
  reset(0);map.fail=f;map.persistent=persistent;
  tcpci_set_vconn(&tcpc,true);map.fail=0;assert(!tcpci_set_vconn(&tcpc,false));assert_off();cases++;
  reset(0);assert(!tcpci_set_vconn(&tcpc,true));map.ops=0;map.fail=f;map.persistent=persistent;
  tcpci_set_vconn(&tcpc,false);map.fail=0;assert(!tcpci_set_vconn(&tcpc,false));assert_off();cases++;
 }
 reset(0);for(int i=0;i<1000;i++) {assert(!tcpci_set_vconn(&tcpc,true));assert(!tcpci_set_vconn(&tcpc,true));assert(!tcpci_set_vconn(&tcpc,false));assert(!tcpci_set_vconn(&tcpc,false));assert_off();cases++;}
 printf("MT6360 VCONN passed %d protection, fault, I2C failure and repeated-toggle cases\n",cases);
}
'''
source = work / 'mt6360-vconn.c'
source.write_text(pre + definitions + '\n' + callbacks + caller + post)
command = ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
           '-Wno-unused-parameter', '-Wno-unused-function']
command += shlex.split(os.environ.get('CFLAGS', ''))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
baseline = work / 'mt6360-vconn-baseline'
subprocess.run(command + ['-DBASELINE', str(source), '-o', str(baseline)], check=True)
result = subprocess.run([str(baseline)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
(work / 'baseline.log').write_bytes(result.stdout + result.stderr)
if result.returncode != -signal.SIGABRT:
    raise SystemExit(f'Expected the original unprotected sequence to fail, got {result.returncode}')
print('Original TCPCI path reproduces the missing protection sequence')
binary = work / 'mt6360-vconn'
subprocess.run(command + [str(source), '-o', str(binary)], check=True)
subprocess.run([str(binary)], check=True)
