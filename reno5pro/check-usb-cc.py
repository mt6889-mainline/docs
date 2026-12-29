#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the MT6360 IRQ recheck against a modeled transient Ra report.

The actual driver function is compiled against a register model. The model
checks the eligible states, read errors and continued IRQ delivery. It cannot
verify the electrical pulse duration or replace a physical attachment test.
"""
import os
from pathlib import Path
import resource
import shlex
import signal
import subprocess

root = Path(__file__).resolve().parents[2]
work = root / '.work/usb-cc-check'
work.mkdir(parents=True, exist_ok=True)
driver = (root / 'linux-7.4/drivers/usb/typec/tcpm/tcpci_mt6360.c').read_text()
header = (root / 'linux-7.4/include/linux/usb/tcpci.h').read_text()
definitions = driver[driver.index('#define MT6360_REG_PHYCTRL1'):
                     driver.index('struct mt6360_tcpc_info {')]
prefixes = ('#define TCPC_ALERT', '#define TCPC_ROLE_CTRL',
            '#define TCPC_CC_STATUS', '#define TCPC_TCPC_CTRL')
definitions += '\n'.join(line for line in header.splitlines()
                         if line.startswith(prefixes))
functions = driver[driver.index('static void mt6360_tcpc_recheck_cc('):
                   driver.index('static int mt6360_tcpc_probe(')]
pre = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#define BIT(n) (1U << (n))
#define GENMASK(h,l) (((1U << ((h)-(l)+1))-1) << (l))
#define FIELD_GET(mask,v) (((v) & (mask)) >> __builtin_ctz(mask))
#define READ_ONCE(x) (x)
typedef int irqreturn_t;
struct regmap {unsigned int regs[256]; int ops, fail;};
struct tcpci_data {struct regmap *regmap;};
struct tcpci {int unused;};
struct mt6360_tcpc_info {struct tcpci_data tdata; struct tcpci *tcpci; bool sourcing;};
static struct regmap map;
static struct tcpci tcpci;
static struct mt6360_tcpc_info mti;
static int delays, calls, observed, clear_ra;
static int regmap_read(struct regmap *m,int r,unsigned int *v) {
 if(++m->ops==m->fail)return -EIO;
 *v=m->regs[r];return 0;
}
static void usleep_range(int min,int max) {
 assert(min==3000 && max==4000);delays++;
 if(clear_ra) {
  unsigned int mask=map.regs[0x19]&1 ? 12 : 3;
  unsigned int rd=map.regs[0x19]&1 ? 8 : 2;
  map.regs[0x1d]=(map.regs[0x1d]&~mask)|rd;
 }
}
static int tcpci_irq(struct tcpci *t) {
 assert(t==&tcpci);calls++;observed=map.regs[0x1d];return 1;
}
'''
post = r'''
static void reset(void) {
 memset(&map,0,sizeof(map));delays=calls=observed=clear_ra=0;
 mti=(struct mt6360_tcpc_info){.tdata={&map},.tcpci=&tcpci,.sourcing=true};
 map.regs[TCPC_ALERT]=TCPC_ALERT_CC_STATUS;
 map.regs[TCPC_ROLE_CTRL]=7;
 map.regs[TCPC_TCPC_CTRL]=1;
 map.regs[TCPC_CC_STATUS]=4;
}
int main(void) {
 unsigned long cases=0;
 reset();clear_ra=1;
#ifdef BASELINE
 tcpci_irq(&tcpci);
#else
 assert(mt6360_irq(0,&mti)==1);
#endif
 assert(observed==8 && calls==1);
 for(unsigned int role=0;role<256;role++)
 for(unsigned int cc=0;cc<256;cc++)
 for(unsigned int orientation=0;orientation<2;orientation++)
 for(unsigned int source=0;source<2;source++)
 for(unsigned int alert=0;alert<4;alert++) {
  reset();mti.sourcing=source;
  map.regs[TCPC_ROLE_CTRL]=role;
  map.regs[TCPC_CC_STATUS]=cc;
  map.regs[TCPC_TCPC_CTRL]=0x60|orientation;
  map.regs[TCPC_ALERT]=alert|BIT(9);
  bool expected=source && (alert&1) && !(alert&2) && !(role&64) &&
   !(role&48) && !(cc&48) &&
   (((role>>(orientation*2))&3)==1) && (((cc>>(orientation*2))&3)==1);
  assert(mt6360_irq(0,&mti)==1);
  assert(delays==expected && calls==1 && observed==(int)cc);
  assert(map.regs[TCPC_ROLE_CTRL]==role);
  assert(map.regs[TCPC_TCPC_CTRL]==(0x60|orientation));cases++;
 }
 for(int fail=1;fail<=4;fail++) {
  reset();map.fail=fail;assert(mt6360_irq(0,&mti)==1);
  assert(!delays && calls==1);cases++;
 }
 for(unsigned int alerts=0;alerts<256;alerts++) {
  reset();map.regs[TCPC_ALERT]=alerts;
  assert(mt6360_irq(0,&mti)==1);
  assert(delays==!!((alerts&1) && !(alerts&126)) && calls==1);cases++;
 }
 printf("MT6360 CC recheck passed %lu role, polarity, status, alert and I2C error cases\n",cases);
}
'''
source = work / 'mt6360-cc.c'
source.write_text(pre + definitions + '\n' + functions + post)
command = ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
           '-Wno-unused-parameter', '-Wno-unused-function']
command += shlex.split(os.environ.get('CFLAGS', ''))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
baseline = work / 'mt6360-cc-baseline'
subprocess.run(command + ['-DBASELINE', str(source), '-o', str(baseline)], check=True)
result = subprocess.run([str(baseline)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
(work / 'baseline.log').write_bytes(result.stdout + result.stderr)
if result.returncode != -signal.SIGABRT:
    raise SystemExit(f'Expected immediate processing to fail, got {result.returncode}')
print('Immediate CC processing reproduces the modeled false detach')
binary = work / 'mt6360-cc'
subprocess.run(command + [str(source), '-o', str(binary)], check=True)
subprocess.run([str(binary)], check=True)
