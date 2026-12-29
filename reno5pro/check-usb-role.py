#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile actual MT6885 callbacks against lifecycle and failure stubs.

Run from the project root. These tests cover software ordering and reference
balancing. USB enumeration and electrical behavior still need hardware tests.
"""
from pathlib import Path
import argparse
import os
import resource
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--baseline', metavar='REVISION',
                    help='also reproduce the original shared-port handover failure')
args = parser.parse_args()

root = Path(__file__).resolve().parents[2]
work = root / '.work/usb-role-check'
work.mkdir(parents=True, exist_ok=True)
for name in ('TMPDIR', 'TMP', 'TEMP'):
    os.environ[name] = str(root / '.work/tmp')
source = root / 'linux-7.4/drivers/usb/mtu3'
host = (source / 'mtu3_host.c').read_text()
role = (source / 'mtu3_dr.c').read_text()

def function(text, signature):
    start = text.index(signature)
    end = text.index('{', start) + 1
    depth = 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end] + '\n'

prefix = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#define EPROBE_DEFER 517
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t,m)))
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define mtu3_dbg_trace(...) ((void)0)
#define spin_lock_irqsave(p,f) ((void)(p), (f)=0)
#define spin_unlock_irqrestore(p,f) ((void)(p), (void)(f))
enum usb_role { USB_ROLE_NONE, USB_ROLE_HOST, USB_ROLE_DEVICE };
enum usb_dr_mode { USB_DR_MODE_HOST, USB_DR_MODE_PERIPHERAL, USB_DR_MODE_OTG };
enum phy_mode { PHY_MODE_USB_HOST, PHY_MODE_USB_DEVICE };
enum { MTU3_DR_FORCE_HOST, MTU3_DR_FORCE_DEVICE, USB_SPEED_UNKNOWN, USB_SPEED_HIGH };
struct work_struct { int unused; };
struct device_node { bool compatible; };
struct device { struct device_node *of_node; };
struct platform_device { struct device dev; };
struct mtu3 { int lock; bool connected; struct { int speed; } g; bool active, softconnect; };
struct otg_switch_mtk {
 struct work_struct dr_work;
 enum usb_role desired_role, default_role;
};
struct ssusb_mtk {
 struct device *dev; struct mtu3 *u3d;
 struct otg_switch_mtk otg_switch;
 enum usb_dr_mode dr_mode;
 bool is_host, host_role_reinit;
 int u2_ports, u3_ports, num_phys; void **phys;
};
static struct device_node node;
static struct device dev = { &node };
static struct platform_device child;
static struct mtu3 mtu;
static struct ssusb_mtk ss;
static void *phys[1];
static bool strict, host_added, child_exists, missing_node, missing_child;
static int populate_error, attach_result, pm_error, phy_error;
static int node_refs, child_refs, pm_refs, events[64], count, cases;
enum { GET_PM=1, PUT_PM, DISCONNECT, STOP_DEVICE, START_DEVICE, POPULATE,
 REMOVE, ATTACH, PHY_HOST, PHY_DEVICE, FORCE_HOST, FORCE_DEVICE,
 PORT_HOST, PORT_DEVICE, VBUS_ON, VBUS_OFF };
static void event(int value) { assert(count < 64); events[count++]=value; }
static struct ssusb_mtk *otg_sx_to_ssusb(struct otg_switch_mtk *o) {
 return container_of(o, struct ssusb_mtk, otg_switch);
}
static bool of_device_is_compatible(struct device_node *n, const char *name) {
 (void)name; return n && n->compatible;
}
static int pm_runtime_resume_and_get(struct device *d) {
 (void)d; event(GET_PM); if(pm_error) return pm_error; pm_refs++; return 0;
}
static void pm_runtime_put(struct device *d) { (void)d; event(PUT_PM); assert(pm_refs--==1); }
static int of_platform_populate(struct device_node *n, void *a, void *b, struct device *d) {
 (void)n; (void)a; (void)b; (void)d; event(POPULATE);
 if(strict) assert(!mtu.active);
 child_exists=true; return populate_error;
}
static void of_platform_depopulate(struct device *d) {
 (void)d; event(REMOVE); child_exists=false; host_added=false;
}
static struct device_node *of_get_compatible_child(struct device_node *n, const char *name) {
 (void)n; (void)name; if(missing_node) return NULL; node_refs++; return &node;
}
static struct platform_device *of_find_device_by_node(struct device_node *n) {
 (void)n; if(missing_child || !child_exists) return NULL; child_refs++; return &child;
}
static void of_node_put(struct device_node *n) { (void)n; assert(node_refs--==1); }
static void platform_device_put(struct platform_device *p) { (void)p; assert(child_refs--==1); }
static int device_attach(struct device *d) {
 (void)d; event(ATTACH); if(attach_result>0) host_added=true; return attach_result;
}
static int phy_set_mode(void *p, enum phy_mode mode) {
 (void)p;
 if(strict && mode==PHY_MODE_USB_DEVICE) assert(!host_added);
 event(mode==PHY_MODE_USB_HOST ? PHY_HOST : PHY_DEVICE); return phy_error;
}
static void mtu3_gadget_disconnect(struct mtu3 *m) {
 assert(m->active); event(DISCONNECT); m->g.speed=USB_SPEED_UNKNOWN;
}
static void mtu3_stop(struct mtu3 *m) {
 if(strict) assert(!m->connected && m->g.speed==USB_SPEED_UNKNOWN);
 event(STOP_DEVICE); m->active=false;
}
static void mtu3_start(struct mtu3 *m) { event(START_DEVICE); m->active=true; }
static void ssusb_set_force_mode(struct ssusb_mtk *s, int mode) {
 (void)s; event(mode==MTU3_DR_FORCE_HOST ? FORCE_HOST : FORCE_DEVICE);
}
static void switch_port_to_host(struct ssusb_mtk *s) {
 if(s->host_role_reinit) assert(host_added); event(PORT_HOST);
}
static void switch_port_to_device(struct ssusb_mtk *s) {
 if(s->host_role_reinit) assert(!host_added); event(PORT_DEVICE);
}
static int ssusb_set_vbus(struct otg_switch_mtk *o, int on) {
 (void)o; event(on ? VBUS_ON : VBUS_OFF); return 0;
}
static void host_ports_num_get(struct ssusb_mtk *s) { (void)s; }
static int ssusb_host_enable(struct ssusb_mtk *s) { (void)s; return 0; }
'''
callbacks = '\n'.join([
    function(host, 'static void ssusb_host_setup('),
    function(host, 'int ssusb_host_role_switch('),
    function(role, 'static int ssusb_role_set_phy('),
    function(role, 'static void ssusb_mode_sw_work('),
])
suffix = r'''
static void reset(bool current_host) {
 node.compatible=true; strict=true; missing_node=missing_child=false;
 populate_error=pm_error=phy_error=0; attach_result=1;
 node_refs=child_refs=pm_refs=count=0; host_added=child_exists=current_host;
 mtu=(struct mtu3){.connected=!current_host,.g.speed=USB_SPEED_HIGH,
                  .active=!current_host,.softconnect=true};
 ss=(struct ssusb_mtk){.dev=&dev,.u3d=&mtu,.is_host=current_host,
                     .host_role_reinit=true,.num_phys=1,.phys=phys,
                     .dr_mode=USB_DR_MODE_OTG,.u2_ports=1};
 ss.otg_switch.default_role=USB_ROLE_DEVICE;
 ss.otg_switch.desired_role=current_host ? USB_ROLE_DEVICE : USB_ROLE_HOST;
}
static void check_refs(void) { assert(!node_refs && !child_refs && !pm_refs); cases++; }
static void expect(const int *values, int n) {
 assert(count==n); for(int i=0;i<n;i++) assert(events[i]==values[i]); check_refs();
}
#define EXPECT(...) do { int v[]={__VA_ARGS__}; expect(v, sizeof(v)/sizeof(*v)); } while(0)
int main(void) {
 for(int compatible=0;compatible<2;compatible++)
 for(int mode=0;mode<3;mode++) for(int u2=0;u2<4;u2++) for(int u3=0;u3<3;u3++) {
  reset(false); strict=false; node.compatible=compatible;
  ss.dr_mode=mode; ss.u2_ports=u2; ss.u3_ports=u3; ssusb_host_setup(&ss);
  assert(ss.host_role_reinit==(compatible && mode==USB_DR_MODE_OTG && u2==1 && u3==0));
  check_refs();
 }
 reset(false); ssusb_mode_sw_work(&ss.otg_switch.dr_work);
 EXPECT(GET_PM,DISCONNECT,PHY_HOST,FORCE_HOST,STOP_DEVICE,POPULATE,ATTACH,PORT_HOST,VBUS_ON,PUT_PM);
 assert(ss.is_host && host_added && !mtu.active && mtu.softconnect);
 reset(true); ssusb_mode_sw_work(&ss.otg_switch.dr_work);
 EXPECT(GET_PM,REMOVE,PHY_DEVICE,FORCE_DEVICE,VBUS_OFF,PORT_DEVICE,START_DEVICE,PUT_PM);
 assert(!ss.is_host && !host_added && mtu.active && mtu.softconnect);
 for(int current=0;current<2;current++) for(int desired=0;desired<3;desired++)
 for(int fallback=1;fallback<3;fallback++) {
  reset(current); ss.otg_switch.desired_role=desired; ss.otg_switch.default_role=fallback;
  ssusb_mode_sw_work(&ss.otg_switch.dr_work);
  int effective=desired ? desired : fallback;
  assert(ss.is_host==(effective==USB_ROLE_HOST)); check_refs();
 }
 for(int failure=0;failure<7;failure++) {
  reset(false);
  switch(failure) {
  case 0: populate_error=-ENOMEM; break;
  case 1: missing_node=true; break;
  case 2: missing_child=true; break;
  case 3: attach_result=0; break;
  case 4: attach_result=-ENODEV; break;
  case 5: attach_result=-EPROBE_DEFER; break;
  case 6: attach_result=-ENOMEM; break;
  }
  ssusb_mode_sw_work(&ss.otg_switch.dr_work);
  assert(!ss.is_host && !host_added && !child_exists && mtu.active);
  assert(events[count-1]==PUT_PM && events[count-2]==START_DEVICE); check_refs();
 }
 for(int current=0;current<2;current++) {
  reset(current); pm_error=-EIO; ssusb_mode_sw_work(&ss.otg_switch.dr_work);
  assert(ss.is_host==current && count==1 && events[0]==GET_PM); check_refs();
  reset(current); phy_error=-EIO; ssusb_mode_sw_work(&ss.otg_switch.dr_work);
  assert(ss.is_host==current && host_added==current); check_refs();
 }
 reset(false); strict=false; node.compatible=false; ss.host_role_reinit=false;
 ssusb_mode_sw_work(&ss.otg_switch.dr_work);
 EXPECT(GET_PM,FORCE_HOST,STOP_DEVICE,PORT_HOST,VBUS_ON,PUT_PM);
 reset(true); strict=false; node.compatible=false; ss.host_role_reinit=false;
 ssusb_mode_sw_work(&ss.otg_switch.dr_work);
 EXPECT(GET_PM,FORCE_DEVICE,VBUS_OFF,PORT_DEVICE,START_DEVICE,PUT_PM);
 reset(false);
 for(int i=0;i<1000;i++) {
  mtu.connected=true; mtu.g.speed=USB_SPEED_HIGH;
  count=0; ss.otg_switch.desired_role=USB_ROLE_HOST;
  ssusb_mode_sw_work(&ss.otg_switch.dr_work); assert(host_added && ss.is_host); check_refs();
  count=0; ss.otg_switch.desired_role=USB_ROLE_DEVICE;
  ssusb_mode_sw_work(&ss.otg_switch.dr_work); assert(!host_added && !ss.is_host); check_refs();
 }
 printf("MT6885 role lifecycle passed %d configuration, ordering, failure and session cases\n",cases);
}
'''
out = work / 'mt6885-role.c'
out.write_text(prefix + callbacks + suffix)
exe = work / 'mt6885-role'
subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                '-Wno-misleading-indentation', str(out), '-o', str(exe)], check=True)
subprocess.run([str(exe)], check=True)

if args.baseline:
    baseline = subprocess.check_output(
        ['git', '-C', str(root / 'linux-7.4'), 'show',
         args.baseline + ':drivers/usb/mtu3/mtu3_dr.c'], text=True)
    main = r'''
int main(void) {
 strict=true; host_added=true; node.compatible=true;
 mtu=(struct mtu3){.active=false,.softconnect=true};
 ss=(struct ssusb_mtk){.dev=&dev,.u3d=&mtu,.host_role_reinit=true,.is_host=true};
 ss.otg_switch.desired_role=USB_ROLE_DEVICE;
 ssusb_mode_sw_work(&ss.otg_switch.dr_work);
 assert(!host_added);
}
'''
    out = work / 'baseline-role.c'
    out.write_text(prefix + '\n#define pm_runtime_get_sync pm_runtime_resume_and_get\n'
                   + function(baseline, 'static void ssusb_mode_sw_work(') + main)
    exe = out.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra',
                    '-Wno-unused-function', '-Wno-unused-variable',
                    '-Wno-misleading-indentation', str(out), '-o', str(exe)], check=True)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    result = subprocess.run([str(exe)], capture_output=True, text=True)
    (work / 'baseline-result.log').write_text(result.stderr)
    if result.returncode != -6 or '!host_added' not in result.stderr:
        raise SystemExit('Baseline did not reproduce the expected host-lifetime failure')
    print('Baseline reproduced the shared-port host-to-device failure')
