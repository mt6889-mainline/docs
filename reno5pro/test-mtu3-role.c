// SPDX-License-Identifier: GPL-2.0-only
/* Mock hardware around the actual MTU3 role and sleep callbacks. */

#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#define EPROBE_DEFER 517
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define mtu3_dbg_trace(...) ((void)0)
#define spin_lock_irqsave(p, f) ((void)(p), (f) = 0)
#define spin_unlock_irqrestore(p, f) ((void)(p), (void)(f))
enum usb_role { USB_ROLE_NONE, USB_ROLE_HOST, USB_ROLE_DEVICE };
enum usb_dr_mode { USB_DR_MODE_HOST, USB_DR_MODE_PERIPHERAL, USB_DR_MODE_OTG };
enum phy_mode { PHY_MODE_USB_HOST, PHY_MODE_USB_DEVICE };
enum {
	MTU3_DR_FORCE_HOST,
	MTU3_DR_FORCE_DEVICE,
	USB_SPEED_UNKNOWN,
	USB_SPEED_HIGH
};
struct work_struct {
	int unused;
};
struct device_node {
	bool compatible;
};
struct device {
	struct device_node *of_node;
};
struct platform_device {
	struct device dev;
};
struct mtu3 {
	int lock;
	bool connected;
	struct {
		int speed;
	} g;
	bool is_active, softconnect;
	void *gadget_driver;
	int irq;
};
struct otg_switch_mtk {
	struct work_struct dr_work;
	enum usb_role desired_role, default_role;
};
struct ssusb_mtk {
	struct device *dev;
	struct mtu3 *u3d;
	struct otg_switch_mtk otg_switch;
	enum usb_dr_mode dr_mode;
	bool is_host, host_role_reinit;
	int u2_ports, u3_ports, num_phys;
	void **phys;
};
static struct device_node node;
static struct device dev = {&node};
static struct platform_device child;
static struct mtu3 mtu;
static struct ssusb_mtk ss;
static void *phys[1];
static bool strict, host_added, child_exists, missing_node, missing_child;
static bool source_vbus;
static int populate_error, attach_result, pm_error, phy_error;
static int node_refs, child_refs, pm_refs, events[64], count, cases;
enum {
	GET_PM = 1,
	PUT_PM,
	DISCONNECT,
	STOP_DEVICE,
	START_DEVICE,
	POPULATE,
	REMOVE,
	ATTACH,
	PHY_HOST,
	PHY_DEVICE,
	FORCE_HOST,
	FORCE_DEVICE,
	PORT_HOST,
	PORT_DEVICE,
	VBUS_ON,
	VBUS_OFF
};
static void event(int value)
{
	assert(count < 64);
	events[count++] = value;
}
static struct ssusb_mtk *otg_sx_to_ssusb(struct otg_switch_mtk *o)
{
	return container_of(o, struct ssusb_mtk, otg_switch);
}
static bool of_device_is_compatible(struct device_node *n, const char *name)
{
	(void)name;
	return n && n->compatible;
}
static int pm_runtime_resume_and_get(struct device *d)
{
	(void)d;
	event(GET_PM);
	if (pm_error)
		return pm_error;
	pm_refs++;
	return 0;
}
static void pm_runtime_put(struct device *d)
{
	(void)d;
	event(PUT_PM);
	assert(pm_refs-- == 1);
}
static int of_platform_populate(struct device_node *n, void *a, void *b,
				struct device *d)
{
	(void)n;
	(void)a;
	(void)b;
	(void)d;
	event(POPULATE);
	if (strict)
		assert(!mtu.is_active);
	child_exists = true;
	return populate_error;
}
static void of_platform_depopulate(struct device *d)
{
	(void)d;
	event(REMOVE);
	child_exists = false;
	host_added = false;
}
static struct device_node *of_get_compatible_child(struct device_node *n,
						   const char *name)
{
	(void)n;
	(void)name;
	if (missing_node)
		return NULL;
	node_refs++;
	return &node;
}
static struct platform_device *of_find_device_by_node(struct device_node *n)
{
	(void)n;
	if (missing_child || !child_exists)
		return NULL;
	child_refs++;
	return &child;
}
static void of_node_put(struct device_node *n)
{
	(void)n;
	assert(node_refs-- == 1);
}
static void platform_device_put(struct platform_device *p)
{
	(void)p;
	assert(child_refs-- == 1);
}
static int device_attach(struct device *d)
{
	(void)d;
	event(ATTACH);
	if (attach_result > 0)
		host_added = true;
	return attach_result;
}
static int phy_set_mode(void *p, enum phy_mode mode)
{
	(void)p;
	if (strict && mode == PHY_MODE_USB_DEVICE)
		assert(!host_added);
	event(mode == PHY_MODE_USB_HOST ? PHY_HOST : PHY_DEVICE);
	return phy_error;
}
static void mtu3_gadget_disconnect(struct mtu3 *m)
{
	assert(m->is_active);
	event(DISCONNECT);
	m->g.speed = USB_SPEED_UNKNOWN;
}
static void mtu3_stop(struct mtu3 *m)
{
	if (strict)
		assert(!m->connected && m->g.speed == USB_SPEED_UNKNOWN);
	event(STOP_DEVICE);
	m->is_active = false;
}
static void mtu3_start(struct mtu3 *m)
{
	event(START_DEVICE);
	m->is_active = true;
}
static void ssusb_set_force_mode(struct ssusb_mtk *s, int mode)
{
	(void)s;
	event(mode == MTU3_DR_FORCE_HOST ? FORCE_HOST : FORCE_DEVICE);
}
static void switch_port_to_host(struct ssusb_mtk *s)
{
	if (s->host_role_reinit)
		assert(host_added);
	event(PORT_HOST);
}
static void switch_port_to_device(struct ssusb_mtk *s)
{
	if (s->host_role_reinit)
		assert(!host_added);
	event(PORT_DEVICE);
}
static int ssusb_set_vbus(struct otg_switch_mtk *o, int on)
{
	(void)o;
	assert(source_vbus != !!on);
	source_vbus = !!on;
	event(on ? VBUS_ON : VBUS_OFF);
	return 0;
}
static void host_ports_num_get(struct ssusb_mtk *s) { (void)s; }
static int ssusb_host_enable(struct ssusb_mtk *s)
{
	(void)s;
	return 0;
}
typedef int pm_message_t;
#define PMSG_IS_AUTO(m) ((m) == 1)
static void mtu3_dev_on_off(struct mtu3 *m, int on)
{
	(void)on;
	assert(m->is_active);
}
static void mtu3_dev_suspend(struct mtu3 *m) { (void)m; }
static void mtu3_dev_resume(struct mtu3 *m) { (void)m; }
static void synchronize_irq(int irq) { (void)irq; }
struct usb_role_switch {
	struct ssusb_mtk *data;
};
static struct ssusb_mtk *usb_role_switch_get_drvdata(struct usb_role_switch *sw)
{
	return sw->data;
}

#include "mtu3-callbacks.inc"

static struct usb_role_switch sw = {&ss};
static void reset(enum usb_role role)
{
	node.compatible = true;
	strict = true;
	missing_node = missing_child = false;
	populate_error = pm_error = phy_error = 0;
	attach_result = 1;
	node_refs = child_refs = pm_refs = count = 0;
	host_added = child_exists = role == USB_ROLE_HOST;
	source_vbus = role == USB_ROLE_HOST;
	mtu = (struct mtu3){.connected = role == USB_ROLE_DEVICE,
			    .g.speed = role == USB_ROLE_DEVICE
					   ? USB_SPEED_HIGH
					   : USB_SPEED_UNKNOWN,
			    .is_active = role == USB_ROLE_DEVICE,
			    .softconnect = true,
			    .gadget_driver = &dev};
	ss = (struct ssusb_mtk){.dev = &dev,
				.u3d = &mtu,
				.is_host = role == USB_ROLE_HOST,
				.host_role_reinit = true,
				.num_phys = 1,
				.phys = phys,
				.dr_mode = USB_DR_MODE_OTG,
				.u2_ports = 1};
	ss.otg_switch.default_role = USB_ROLE_DEVICE;
}
static void request(enum usb_role role)
{
	count = 0;
	ss.otg_switch.desired_role = role;
	ssusb_mode_sw_work(&ss.otg_switch.dr_work);
	assert(!node_refs && !child_refs && !pm_refs);
	cases++;
}
int main(void)
{
	for (int compatible = 0; compatible < 2; compatible++)
		for (int mode = 0; mode < 3; mode++)
			for (int u2 = 0; u2 < 4; u2++)
				for (int u3 = 0; u3 < 3; u3++) {
					reset(USB_ROLE_NONE);
					strict = false;
					node.compatible = compatible;
					ss.dr_mode = mode;
					ss.u2_ports = u2;
					ss.u3_ports = u3;
					ssusb_host_setup(&ss);
					assert(ss.host_role_reinit ==
					       (compatible &&
						mode == USB_DR_MODE_OTG &&
						u2 == 1 && u3 == 0));
					cases++;
				}
	reset(USB_ROLE_DEVICE);
	request(USB_ROLE_NONE);
	assert(!mtu.connected && !mtu.is_active &&
	       mtu.g.speed == USB_SPEED_UNKNOWN);
	assert(mtu.softconnect && ssusb_role_sw_get(&sw) == USB_ROLE_NONE);
	request(USB_ROLE_NONE);
	assert(count == 0);
	request(USB_ROLE_DEVICE);
	assert(mtu.is_active && mtu.softconnect);
	assert(count == 3 && events[1] == START_DEVICE);
	assert(ssusb_role_sw_get(&sw) == USB_ROLE_DEVICE);
	for (int current = 0; current < 3; current++)
		for (int desired = 0; desired < 3; desired++)
			for (int fallback = 1; fallback < 3; fallback++) {
				reset(current);
				ss.otg_switch.default_role = fallback;
				request(desired);
				assert(ssusb_role_sw_get(&sw) ==
				       (enum usb_role)desired);
				assert(mtu.is_active ==
				       (desired == USB_ROLE_DEVICE));
				assert(host_added ==
				       (desired == USB_ROLE_HOST));
				assert(mtu.softconnect);
			}
	for (int current = USB_ROLE_HOST; current <= USB_ROLE_DEVICE; current++)
		for (int desired = 0; desired < 3; desired++)
			for (int fallback = 1; fallback < 3; fallback++) {
				reset(current);
				strict = false;
				ss.host_role_reinit = false;
				ss.otg_switch.default_role = fallback;
				request(desired);
				assert(ssusb_role_sw_get(&sw) ==
				       (enum usb_role)(desired ? desired
							       : fallback));
			}
	for (int current = 0; current < 3; current++)
		for (int desired = 0; desired < 3; desired++) {
			reset(current);
			pm_error = -EIO;
			request(desired);
			assert(ssusb_role_sw_get(&sw) ==
			       (enum usb_role)current);
		}
	for (int desired = USB_ROLE_NONE; desired <= USB_ROLE_DEVICE;
	     desired += USB_ROLE_DEVICE) {
		reset(USB_ROLE_HOST);
		phy_error = -EIO;
		request(desired);
		assert(ss.is_host && host_added);
	}
	for (int current = 0; current < 3; current++)
		for (int failure = 0; failure < 7; failure++) {
			if (current == USB_ROLE_HOST)
				continue;
			reset(current);
			switch (failure) {
			case 0:
				populate_error = -ENOMEM;
				break;
			case 1:
				missing_node = true;
				break;
			case 2:
				missing_child = true;
				break;
			case 3:
				attach_result = 0;
				break;
			case 4:
				attach_result = -ENODEV;
				break;
			case 5:
				attach_result = -EPROBE_DEFER;
				break;
			case 6:
				attach_result = -ENOMEM;
				break;
			}
			request(USB_ROLE_HOST);
			assert(!ss.is_host && !host_added && !child_exists);
			assert(mtu.is_active == (current == USB_ROLE_DEVICE));
		}
	for (int current = 0; current < 3; current++)
		for (int automatic = 0; automatic < 2; automatic++) {
			reset(current);
			assert(ssusb_gadget_suspend(&ss, automatic) ==
			       (current == USB_ROLE_DEVICE && automatic ? -EBUSY
									: 0));
			assert(ssusb_gadget_resume(&ss, automatic) == 0);
			cases++;
		}
	reset(USB_ROLE_DEVICE);
	for (int i = 0; i < 1000; i++) {
		mtu.connected = true;
		mtu.g.speed = USB_SPEED_HIGH;
		request(USB_ROLE_NONE);
		assert(!mtu.connected && !mtu.is_active);
		request(USB_ROLE_DEVICE);
		assert(mtu.is_active);
		request(USB_ROLE_HOST);
		assert(ss.is_host && host_added);
		request(USB_ROLE_NONE);
		assert(!ss.is_host && !host_added && !mtu.is_active);
		request(USB_ROLE_DEVICE);
		assert(mtu.is_active);
	}
	printf("PASS %d detach, attach, host, fallback, PM and failure cases\n",
	       cases);
}
