// SPDX-License-Identifier: GPL-2.0-only
/* Opt-in diagnostic client. Staged into a test kernel by stage-board-test.py. */
#include <linux/capability.h>
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/err.h>
#include <linux/i2c.h>
#include <linux/io.h>
#include <linux/iopoll.h>
#include <linux/mailbox/mtk-cmdq-mailbox-ext.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/pm.h>
#include <linux/pm_runtime.h>
#include <linux/regmap.h>
#include <linux/slab.h>
#include <linux/soc/mediatek/mtk-cmdq-ext.h>

#define TEST_BYTES 4096
#define TEST_WORDS 64
#define TEST_SOURCE 64
#define TEST_DESTINATION 1088

struct cmdq_test {
	struct cmdq_client *client;
	/* Serialize diagnostics and protect their result counters. */
	struct mutex lock;
	u32 completed;
	u32 i2c_completed;
	u32 mismatch_offset;
	u32 observed;
	u32 expected;
	size_t packet_bytes;
	int result;
};

struct i2c_test {
	const char *name;
	u16 reg;
	u16 expected;
	u16 mask;
	u8 address_bytes;
	u8 value_bytes;
	bool regmap;
};

/* Read-only IDs and the gauge voltage. No configuration registers are written. */
static const struct i2c_test i2c_tests[] = {
	{ "0-0048", 0x52, 0x3792, 0xffff, 1, 3 },
	{ "2-0036", 0x300a, 0x5664, 0xffff, 2, 2 },
	{ "3-0035", 0x00, 0x01, 0xff, 0, 0, true },
	{ "4-0010", 0x0016, 0x0615, 0xffff, 2, 2 },
	{ "5-0034", 0x300, 0x50, 0xf0, 0, 0, true },
	{ "6-0034", 0x03, 0x0c74, 0xffff, 0, 0, true },
	{ "7-0055", 0x08, 0, 0, 1, 2 },
	{ "8-0010", 0x0016, 0x0319, 0xffff, 2, 2 },
	{ "9-005a", 0x00, 0x97, 0xff, 0, 0, true },
};

static int board_i2c_read(struct device *dev, const struct i2c_test *test,
			  unsigned int *value)
{
	struct i2c_client *client = to_i2c_client(dev);
	u8 address[] = { test->reg >> 8, test->reg };
	u8 data[3];
	struct i2c_msg messages[] = {
		{ .addr = client->addr, .len = test->address_bytes,
		  .buf = address + 2 - test->address_bytes },
		{ .addr = client->addr, .flags = I2C_M_RD,
		  .len = test->value_bytes, .buf = data },
	};
	struct regmap *map;
	int ret;

	if (test->regmap) {
		map = dev_get_regmap(dev, NULL);
		return map ? regmap_read_bypassed(map, test->reg, value) : -ENODEV;
	}
	ret = i2c_transfer(client->adapter, messages, ARRAY_SIZE(messages));
	if (ret != ARRAY_SIZE(messages))
		return ret < 0 ? ret : -EIO;
	*value = 0;
	for (unsigned int i = 0; i < test->value_bytes; i++)
		*value = (*value << 8) | data[i];
	return 0;
}

static ssize_t i2c_store(struct device *dev, struct device_attribute *attribute,
			 const char *buffer, size_t size)
{
	struct cmdq_test *test = dev_get_drvdata(dev);
	unsigned int count;
	int ret;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	ret = kstrtouint(buffer, 0, &count);
	if (ret)
		return ret;
	if (!count || count > 100)
		return -EINVAL;
	if (!mutex_trylock(&test->lock))
		return -EBUSY;
	pm_stay_awake(dev);
	for (unsigned int i = 0; i < ARRAY_SIZE(i2c_tests); i++) {
		const struct i2c_test *entry = &i2c_tests[i];
		struct device *target;
		unsigned int value = 0;
		bool powered;

		target = bus_find_device_by_name(&i2c_bus_type, NULL, entry->name);
		if (!target) {
			ret = -ENODEV;
			break;
		}
		powered = pm_runtime_enabled(target);
		if (powered) {
			ret = pm_runtime_resume_and_get(target);
			if (ret < 0) {
				put_device(target);
				break;
			}
		}
		for (unsigned int repeat = 0; repeat < count; repeat++) {
			ret = board_i2c_read(target, entry, &value);
			if (!ret && (value & entry->mask) != entry->expected)
				ret = -ENODEV;
			if (ret)
				break;
			test->i2c_completed++;
		}
		if (powered)
			pm_runtime_put_sync(target);
		dev_info(dev, "I2C %s value %#x result %d\n",
			 entry->name, value, ret);
		put_device(target);
		if (ret)
			break;
	}
	pm_relax(dev);
	test->result = ret;
	mutex_unlock(&test->lock);
	return ret ? ret : size;
}
static DEVICE_ATTR_WO(i2c);

static ssize_t board_larb_report(struct device *dev, const char *name,
				 char *buffer)
{
	struct device *target;
	struct resource *resource;
	void __iomem *base;
	ssize_t size;
	u32 first;
	int ret;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	target = bus_find_device_by_name(&platform_bus_type, NULL, name);
	if (!target)
		return -ENODEV;
	resource = platform_get_resource(to_platform_device(target),
					 IORESOURCE_MEM, 0);
	if (!resource) {
		size = -ENODEV;
		goto put_device;
	}
	ret = pm_runtime_resume_and_get(target);
	if (ret < 0) {
		size = ret;
		goto put_device;
	}
	base = ioremap(resource->start, resource_size(resource));
	if (!base) {
		size = -ENOMEM;
		goto put_runtime;
	}
	first = readl(base);
	usleep_range(1000, 2000);

	size = sysfs_emit(buffer, "%s status %#x delayed %#x sleep %#x config %#x sw %#x bus %#x fifo %#x ext %#x int %#x outstanding",
			  name, first, readl(base), readl(base + 0xc),
			  readl(base + 0x24), readl(base + 0x40),
			  readl(base + 0xb4), readl(base + 0xb0),
			  readl(base + 0xc8), readl(base + 0xcc));
	for (unsigned int i = 0; i < 6; i++)
		size += sysfs_emit_at(buffer, size, " %#x",
				      readl(base + 0x280 + i * 4));
	size += sysfs_emit_at(buffer, size, "\n");
	iounmap(base);
put_runtime:
	pm_runtime_put_sync(target);
put_device:
	put_device(target);
	return size;
}

static ssize_t larbs_show(struct device *dev, struct device_attribute *attribute,
			  char *buffer)
{
	static const char * const names[] = {
		"14118000.smi-larb", "14119000.smi-larb",
		"1600d000.smi-larb", "1602e000.smi-larb",
		"17010000.smi-larb", "17810000.smi-larb",
		"1a002000.smi-larb",
	};
	char *line;
	ssize_t size = 0;
	ssize_t ret;

	line = kmalloc(PAGE_SIZE, GFP_KERNEL);
	if (!line)
		return -ENOMEM;
	for (unsigned int i = 0; i < ARRAY_SIZE(names); i++) {
		ret = board_larb_report(dev, names[i], line);
		if (ret < 0) {
			size = ret;
			break;
		}
		size += sysfs_emit_at(buffer, size, "%s", line);
	}
	kfree(line);
	return size;
}
static DEVICE_ATTR_ADMIN_RO(larbs);

static int cmdq_test_packet(struct cmdq_test *test, void *buffer,
			    dma_addr_t address, void *expected, u32 sequence)
{
	struct cmdq_pkt *packet;
	u32 index;
	int ret;

	packet = cmdq_pkt_create(test->client);
	if (IS_ERR(packet))
		return PTR_ERR(packet);

	memset(buffer, 0xa5, TEST_BYTES);
	memset(expected, 0xa5, TEST_BYTES);
	for (index = 0; index < TEST_WORDS; index++) {
		u32 source = TEST_SOURCE + index * sizeof(u32);
		u32 destination = TEST_DESTINATION + index * sizeof(u32);
		u32 value = (sequence * 0x9e3779b9) ^ (index * 0x1020304);
		u32 replacement = ~value;
		u32 mask = index & 1 ? 0xff00ff00 : 0x00ff00ff;

		*(u32 *)(expected + source) = value;
		*(u32 *)(expected + destination) = (value & ~mask) |
						  (replacement & mask);
		ret = cmdq_pkt_write(packet, NULL, address + source, value,
				     U32_MAX);
		if (ret)
			goto destroy_packet;
		ret = cmdq_pkt_mem_move(packet, NULL, address + source,
					address + destination, CMDQ_THR_SPR_IDX3);
		if (ret)
			goto destroy_packet;
		ret = cmdq_pkt_write(packet, NULL, address + destination,
				     replacement, mask);
		if (ret)
			goto destroy_packet;
	}

	test->packet_bytes = packet->cmd_buf_size;
	dma_wmb();
	cmdq_mbox_enable(test->client->chan);
	ret = cmdq_pkt_flush(packet);
	/* Completion wakes the waiter before the IRQ drops its clock vote. */
	cmdq_mbox_stop(test->client);
	cmdq_mbox_disable(test->client->chan);
	if (ret)
		goto destroy_packet;
	dma_rmb();
	for (index = 0; index < TEST_BYTES; index += sizeof(u32)) {
		if (*(u32 *)(buffer + index) == *(u32 *)(expected + index))
			continue;
		test->mismatch_offset = index;
		test->observed = *(u32 *)(buffer + index);
		test->expected = *(u32 *)(expected + index);
		ret = -EILSEQ;
		break;
	}

destroy_packet:
	cmdq_pkt_destroy(packet);
	return ret;
}

static ssize_t run_store(struct device *dev, struct device_attribute *attribute,
			 const char *buffer, size_t size)
{
	struct cmdq_test *test = dev_get_drvdata(dev);
	dma_addr_t address;
	unsigned int count;
	void *memory;
	void *expected;
	int ret;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	ret = kstrtouint(buffer, 0, &count);
	if (ret)
		return ret;
	if (!count || count > 100)
		return -EINVAL;
	if (!mutex_trylock(&test->lock))
		return -EBUSY;

	expected = kmalloc(TEST_BYTES, GFP_KERNEL);
	if (!expected) {
		ret = -ENOMEM;
		goto unlock;
	}
	memory = cmdq_mbox_buf_alloc(test->client, &address);
	if (!memory) {
		ret = -ENOMEM;
		goto free_expected;
	}

	pm_stay_awake(dev);
	for (unsigned int index = 0; index < count; index++) {
		ret = cmdq_test_packet(test, memory, address, expected,
				       test->completed + 1);
		if (ret)
			break;
		test->completed++;
		cond_resched();
	}
	pm_relax(dev);
	cmdq_mbox_buf_free(test->client, memory, address);
free_expected:
	kfree(expected);
unlock:
	test->result = ret;
	mutex_unlock(&test->lock);
	return ret ? ret : size;
}
static DEVICE_ATTR_WO(run);

static ssize_t result_show(struct device *dev, struct device_attribute *attribute,
			   char *buffer)
{
	struct cmdq_test *test = dev_get_drvdata(dev);
	ssize_t size;

	mutex_lock(&test->lock);
	size = sysfs_emit(buffer, "completed %u i2c %u result %d bytes %u words %u packet %zu mismatch %u observed %#x expected %#x\n",
			  test->completed, test->i2c_completed, test->result,
			  TEST_BYTES, TEST_WORDS, test->packet_bytes,
			  test->mismatch_offset, test->observed, test->expected);
	mutex_unlock(&test->lock);
	return size;
}
static DEVICE_ATTR_RO(result);

static struct attribute *cmdq_test_attrs[] = {
	&dev_attr_run.attr,
	&dev_attr_i2c.attr,
	&dev_attr_larbs.attr,
	&dev_attr_result.attr,
	NULL,
};
ATTRIBUTE_GROUPS(cmdq_test);

static int cmdq_test_probe(struct platform_device *pdev)
{
	struct cmdq_test *test;

	test = devm_kzalloc(&pdev->dev, sizeof(*test), GFP_KERNEL);
	if (!test)
		return -ENOMEM;
	test->client = cmdq_mbox_create(&pdev->dev, 0);
	if (IS_ERR_OR_NULL(test->client))
		return test->client ? PTR_ERR(test->client) : -ENODEV;
	mutex_init(&test->lock);
	platform_set_drvdata(pdev, test);
	device_init_wakeup(&pdev->dev, true);
	dev_info(&pdev->dev, "private DMA test ready, no commands submitted\n");
	return 0;
}

static void cmdq_test_remove(struct platform_device *pdev)
{
	struct cmdq_test *test = platform_get_drvdata(pdev);

	cmdq_mbox_destroy(test->client);
	device_init_wakeup(&pdev->dev, false);
}

static const struct of_device_id cmdq_test_of_match[] = {
	{ .compatible = "mediatek,mt6885-cmdq-test" },
	{ }
};
MODULE_DEVICE_TABLE(of, cmdq_test_of_match);

static struct platform_driver cmdq_test_driver = {
	.probe = cmdq_test_probe,
	.remove = cmdq_test_remove,
	.driver = {
		.name = "mt6885-cmdq-test",
		.of_match_table = cmdq_test_of_match,
		.dev_groups = cmdq_test_groups,
		.suppress_bind_attrs = true,
	},
};
module_platform_driver(cmdq_test_driver);

MODULE_DESCRIPTION("MT6885 bounded CMDQ private-memory diagnostic");
MODULE_LICENSE("GPL");
