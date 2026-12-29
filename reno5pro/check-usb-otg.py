#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the MP2650 VBUS operations against fault-injecting host stubs.

Run from the project root. This checks register and GPIO sequencing without
accessing the phone. It does not validate the electrical wiring or USB host.
The test source comes directly from the adjacent Linux 7.4 working tree.
"""
from pathlib import Path
import subprocess
root = Path(__file__).resolve().parents[2]
work = root / '.work/usb-otg-check'
work.mkdir(parents=True, exist_ok=True)
p = (root / 'linux-7.4/drivers/power/supply/mp2650_charger.c').read_text()
def chunk(start,end):return p[p.index(start):p.index(end)]
pre=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define GENMASK(h,l) (((1U << ((h)-(l)+1))-1) << (l))
#define FIELD_GET(mask,v) (((v) & (mask)) >> __builtin_ctz(mask))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define guard(type) (void)
#define lockdep_assert_held(x) (void)(x)
#define dev_err(...) ((void)0)
#define pm_relax(x) ((void)(x))
#define pm_stay_awake(x) ((void)(x))
enum {POWER_SUPPLY_HEALTH_GOOD,POWER_SUPPLY_HEALTH_COLD,POWER_SUPPLY_HEALTH_COOL,POWER_SUPPLY_HEALTH_WARM,POWER_SUPPLY_HEALTH_OVERHEAT,POWER_SUPPLY_HEALTH_OVERVOLTAGE,POWER_SUPPLY_HEALTH_SAFETY_TIMER_EXPIRE,POWER_SUPPLY_HEALTH_WATCHDOG_TIMER_EXPIRE,POWER_SUPPLY_HEALTH_UNSPEC_FAILURE,POWER_SUPPLY_HEALTH_UNKNOWN};
struct i2c_client {int dev;};
struct gpio_desc {int v;};
struct mp2650 {struct i2c_client *client; struct gpio_desc *otg_enable,*input_disable; bool vbus_prepared,sourcing,restore_charge,inhibited; u8 saved_otg_voltage,saved_otg_current; int lock;};
struct regulator_dev {struct mp2650 *chip;};
static int regs[256],ops,fail;
static struct gpio_desc gate,iso;
static struct i2c_client client;
static struct mp2650 chip;
static struct regulator_dev rdev={&chip};
static int i2c_smbus_read_byte_data(struct i2c_client *c,int r) {(void)c;return ++ops==fail?-EIO:regs[r];}
static int i2c_smbus_write_byte_data(struct i2c_client *c,int r,int v) {
 (void)c;if (++ops==fail)return -EIO;
 assert(v>=0 && v<=255);
 if (r==8 && (v & 32)) {
  assert(!(v & (128|64|16|8)));assert(iso.v && gate.v);assert(!(regs[0x13]&14));
  assert((regs[6]&127)==5 && (regs[7]&15)==2);
 }
 regs[r]=v;return 0;
}
static void gpiod_set_value_cansleep(struct gpio_desc *g,int v) {
 if (g==&iso && !v)assert(!(regs[8]&32));g->v=v;
}
static struct mp2650 *rdev_get_drvdata(struct regulator_dev *r) {return r->chip;}
'''
post=r'''
static void reset(int ctrl) {
 for(int i=0;i<256;i++)regs[i]=0;
 chip=(struct mp2650){.client=&client,.otg_enable=&gate,.input_disable=&iso};
 regs[8]=ctrl;regs[6]=0x85;regs[7]=0x91;gate.v=iso.v=ops=fail=0;
}
int main(void) {
 int cases=0;
 for(int ctrl=0;ctrl<256;ctrl++) {
  reset(ctrl);
  int rc=mp2650_vbus_enable(&rdev);
  if(ctrl&(128|64|32|8)) {assert(rc==-EBUSY);assert(!gate.v && !iso.v);}
  else {assert(!rc);assert(mp2650_vbus_is_enabled(&rdev)==1);assert(!mp2650_vbus_disable(&rdev));assert(regs[8]==ctrl);assert(regs[6]==0x85 && regs[7]==0x91);}
  cases++;
 }
 for(int f=1;f<50;f++)for(int ctrl=0;ctrl<=16;ctrl+=16) {
  reset(ctrl);fail=f;int rc=mp2650_vbus_enable(&rdev);
  if(rc)assert(!gate.v);
  fail=0;assert(!mp2650_vbus_disable(&rdev));
  assert(!gate.v && !iso.v && regs[8]==ctrl && regs[6]==0x85 && regs[7]==0x91);cases++;
 }
 for(int f=1;f<16;f++) {
  reset(16);assert(!mp2650_vbus_enable(&rdev));ops=0;fail=f;
  mp2650_vbus_disable(&rdev);assert(!gate.v);
  fail=0;assert(!mp2650_vbus_disable(&rdev));
  assert(!iso.v && regs[8]==16 && regs[6]==0x85 && regs[7]==0x91);cases++;
 }
 for(int st=0;st<256;st++) {
  reset(16);regs[0x13]=st;int rc=mp2650_vbus_enable(&rdev);
  if(st&14) {assert(rc==-EBUSY);assert(!gate.v && !iso.v);}
  else assert(!rc);
  assert(!mp2650_vbus_disable(&rdev));cases++;
 }
 for(int f=1;f<256;f++) {
  reset(16);regs[0x14]=f;assert(mp2650_vbus_enable(&rdev)==-EPERM);
  assert(!gate.v && !iso.v && regs[8]==16);cases++;
 }
 reset(16);chip.inhibited=true;assert(mp2650_vbus_enable(&rdev)==-EBUSY);cases++;
 printf("MP2650 VBUS passed %d control, input, fault and I2C failure cases\n",cases);
}
'''
src=pre+chunk('#define MP2650_INPUT_LIMIT','struct mp2650 {')+chunk('static int mp2650_health','static const struct regulator_ops')+post
out = work / 'mp2650-vbus.c'
out.write_text(src)
exe = work / 'mp2650-vbus'
subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-misleading-indentation',str(out),'-o',str(exe)],check=True)
subprocess.run([str(exe)],check=True)


from pathlib import Path
import subprocess
s=(root / 'linux-7.4/drivers/usb/typec/tcpm/tcpci_mt6360.c').read_text()
a=s.index('static int mt6360_tcpc_set_vbus(');b=s.index('static inline int mt6360_tcpc_write16(',a)
defs='\n'.join(l for l in (root / 'linux-7.4/include/linux/usb/tcpci.h').read_text().splitlines() if l.startswith('#define TCPC_CC_STATUS') or l.startswith('#define TCPC_POWER_STATUS'))
pre=r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#define BIT(n) (1U << (n))
#define GENMASK(h,l) (((1U << ((h)-(l)+1))-1) << (l))
#define FIELD_GET(mask,v) (((v)&(mask)) >> __builtin_ctz(mask))
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
struct tcpci {int unused;};
struct regmap {int cc,power,error;};
struct regulator {int on,error;};
struct tcpci_data {struct regmap *regmap;};
struct mt6360_tcpc_info {struct tcpci_data tdata;struct regulator *vbus;bool sourcing;};
static int regmap_read(struct regmap *m,int r,unsigned int *v) {if(m->error)return -EIO;*v=r==0x1d?m->cc:m->power;return 0;}
static int regulator_enable(struct regulator *r) {if(r->error)return -EIO;r->on++;return 0;}
static int regulator_disable(struct regulator *r) {if(r->error)return -EIO;r->on--;return 0;}
'''
post=r'''
int main(void) {
 int cases=0;
 for(int cc=0;cc<256;cc++)for(int p=0;p<256;p++) {
  struct regmap m={cc,p,0};struct regulator r={0,0};struct mt6360_tcpc_info i={{&m},&r,false};
  int rc=mt6360_tcpc_set_vbus(NULL,&i.tdata,true,false);
  int c=cc&63;bool permitted=(c==2||c==6||c==8||c==9) && (p&8) && !(p&69);
  assert((rc==1)==permitted);assert(r.on==(int)permitted);
  m.cc=63;m.power=255;
  assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,false,true)==1);assert(!r.on && !i.sourcing);cases++;
 }
 struct regmap m={2,8,0};struct regulator r={0,0};struct mt6360_tcpc_info i={{&m},&r,false};
 assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,true,true)==-EINVAL);cases++;
 m.error=1;assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,true,false)==-EIO);assert(!r.on && !i.sourcing);cases++;
 m.error=0;r.error=1;assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,true,false)==-EIO);assert(!r.on && !i.sourcing);cases++;
 r.error=0;assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,true,false)==1);assert(r.on && i.sourcing);
 r.error=1;assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,false,false)==-EIO);assert(r.on && i.sourcing);cases++;
 r.error=0;assert(mt6360_tcpc_set_vbus(NULL,&i.tdata,false,false)==1);assert(!r.on && !i.sourcing);cases++;
 printf("MT6360 passed %d attachment, VBUS and failure cases\n",cases);
}
'''
p=(work / 'mt6360-vbus.c');p.write_text(pre+defs+'\n'+s[a:b]+post)
subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-parameter',str(p),'-o',str(work / 'mt6360-vbus')],check=True)
subprocess.run([str(work / 'mt6360-vbus')],check=True)
