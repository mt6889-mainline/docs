#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$ROOT"
lib=linux-7.4/scripts/dtc/libfdt
src=linux-7.4/arch/arm64/kernel/reno5pro.c
build=$RENO_BUILD
cmp "$build/arch/arm64/boot/dts/mediatek/$RENO_DTB.dtb" \
    "$build/arch/arm64/kernel/reno5pro-board.dtb"
{
cat <<'C'
#include <libfdt.h>
#include <stdio.h>
#include <errno.h>
#include <assert.h>
#include <stdint.h>
#include <endian.h>
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
static uint32_t get_unaligned_le32(const void *p) {
    uint32_t n;
    memcpy(&n, p, sizeof(n));
    return le32toh(n);
}
#define __init
#define __initdata
#define __initconst
#define __aligned(n) __attribute__((aligned(n)))
#define SZ_128K 131072
#define pr_info printf
#define pr_err printf
typedef uint32_t u32;
typedef uint64_t u64;
typedef uint8_t u8;
#define __dtb_reno5pro_board_begin _binary_reno5pro_board_dtb_start
C
sed -n '/^extern const unsigned char/,$p' "$src"
cat <<'C'
static void compare_property(const void *stock, int source, const void *board,
                             int target, const char *key, int len)
{
    int a, b;
    const void *left = fdt_getprop(stock, source, key, &a);
    const void *right = fdt_getprop(board, target, key, &b);

    assert(left && right && a == len && b == len && !memcmp(left, right, len));
}

static int provider(const void *fdt, int node, const char *key)
{
    int len;
    const fdt32_t *id = fdt_getprop(fdt, node, key, &len);

    assert(id && len == sizeof(*id));
    int supplier = fdt_node_offset_by_phandle(fdt, fdt32_to_cpu(*id));
    assert(supplier >= 0);
    return supplier;
}

static void check_modem(const void *stock, const void *board)
{
    int modem = fdt_path_offset(board, "/soc/modem@10209000");
    int attrs = fdt_path_offset(stock, "/md_attr_node");
    int ccif = fdt_path_offset(stock, "/mddriver");
    int dpmaif = fdt_path_offset(stock, "/dpmaif@10014000");
    int len;
    const fdt32_t *ids = fdt_getprop(board, modem, "memory-region", &len);
    assert(ids && len == 3 * sizeof(*ids));
    assert(!strcmp(fdt_getprop(board, modem, "status", NULL), "okay"));
    const char *regions[] = { "mediatek,ccci_tag_mem", "mediatek,ap_md_nc_smem",
                              "mediatek,ap_md_c_smem" };
    for (int i = 0; i < 3; i++) {
        int orig = fdt_node_offset_by_compatible(stock, -1, regions[i]);
        int target = fdt_node_offset_by_phandle(board, fdt32_to_cpu(ids[i]));
        compare_property(stock, orig, board, target, "reg", 16);
        assert(fdt_getprop(board, target, "no-map", NULL));
    }
    compare_property(stock, attrs, board, modem, "mediatek,md_product_name_model_id", 4);
    compare_property(stock, attrs, board, modem, "mediatek,md_drdi_rf_set_idx", 4);
    for (int i = 0; i < 2; i++) {
        const char *key = i ? "interrupts" : "reg";
        int l, r;
        const void *a = fdt_getprop(stock, ccif, key, &l);
        const void *b = fdt_getprop(stock, dpmaif, key, &r);
        const unsigned char *combined = fdt_getprop(board, modem, key, &len);
        assert(a && b && combined && len == l + r);
        assert(!memcmp(a, combined, l) && !memcmp(b, combined + l, r));
    }
    puts("Verified MD1 shared memory, RF selection, registers and IRQs against LK.");
}

static void check_radios(const void *stock, const void *board)
{
    static const struct {
        const char *name;
        int regs, irqs, pool;
    } devices[] = {
        { "/btif@1100c000", 3, 3, 0 },
        { "/consys@18000000", 16, 0, 1 },
        { "/bt@18000000", 7, 2, 0 },
        { "/wifi@18000000", 1, 2, 1 },
    };
    for (size_t i = 0; i < ARRAY_SIZE(devices); i++) {
        char path[40];
        snprintf(path, sizeof(path), "/soc%s", devices[i].name);
        int a = fdt_path_offset(stock, devices[i].name);
        int b = fdt_path_offset(board, path);
        compare_property(stock, a, board, b, "reg", devices[i].regs * 16);
        if (devices[i].irqs)
            compare_property(stock, a, board, b, "interrupts", devices[i].irqs * 12);
        if (!devices[i].pool)
            continue;
        a = provider(stock, a, "memory-region");
        b = provider(board, b, "memory-region");
        compare_property(stock, a, board, b, "size", 8);
        compare_property(stock, a, board, b, "alignment", 8);
        compare_property(stock, a, board, b, "alloc-ranges", 16);
        assert(!strcmp(fdt_get_name(stock, a, NULL), fdt_get_name(board, b, NULL)));
        assert(fdt_getprop(board, b, "no-map", NULL));
    }
    puts("Verified CPH2201 radio registers, IRQs and DMA reservations against OPPO.");
}

static void check_codec_engines(const void *stock, const void *board)
{
    /* The stock decoder lists CORE before LAT. Linux splits the engines. */
    static const struct codec_engine {
        const char *compatible;
        int encoder, irq, larb, ports, nregs;
        int reg[4];
    } engines[] = {
        { "mediatek,mt6885-vdec",     0,  0, 4, 11, 4, { 2, 3, 4, 5 } },
        { "mediatek,mt6885-vdec-lat", 0,  1, 5,  8, 4, { 1, 8, 6, 7 } },
        { "mediatek,mt6885-venc",     1,  0, 7, 17, 1, { 0 } },
        { "mediatek,mt6885-venc-c1",  1, -1, 8, 17, 1, { 1 } },
    };
    int stock_nodes[] = {
        fdt_node_offset_by_compatible(stock, -1, "mediatek,mt6885-vcodec-dec"),
        fdt_node_offset_by_compatible(stock, -1, "mediatek,mt6885-vcodec-enc"),
    };

    for (size_t i = 0; i < ARRAY_SIZE(engines); i++) {
        const struct codec_engine *eng = &engines[i];
        int old = stock_nodes[eng->encoder], len;
        int node = fdt_node_offset_by_compatible(board, -1, eng->compatible);
        assert(node >= 0 && old >= 0);
        const fdt32_t *regs = fdt_getprop(stock, old, "reg", &len);
        assert(regs && len == (eng->encoder ? 2 : 10) * 16);
        const fdt32_t *split = fdt_getprop(board, node, "reg", &len);
        assert(split && len == eng->nregs * 16);
        for (int j = 0; j < eng->nregs; j++)
            assert(!memcmp(split + 4 * j, regs + 4 * eng->reg[j], 16));

        const fdt32_t *irqs = fdt_getprop(stock, old, "interrupts", &len);
        assert(irqs && len == (eng->encoder ? 1 : 2) * 12);
        const fdt32_t *irq = fdt_getprop(board, node, "interrupts", &len);
        if (eng->irq >= 0)
            assert(irq && len == 12 && !memcmp(irq, irqs + 3 * eng->irq, 12));
        else
            assert(!irq && len == -FDT_ERR_NOTFOUND);

        /* The stock codec nodes give just one example port per subsystem. */
        const char *iommu = eng->larb == 4 || eng->larb == 8 ?
            "mediatek,mt6885-iommu-mdp" : "mediatek,mt6885-iommu-mm";
        const fdt32_t *ports = fdt_getprop(board, node, "iommus", &len);
        assert(ports && len == 8 * eng->ports);
        for (int j = 0; j < eng->ports; j++) {
            int id = fdt_node_offset_by_phandle(board, fdt32_to_cpu(ports[j * 2]));
            assert(id >= 0 && !fdt_node_check_compatible(board, id, iommu));
            /* Ports 7 through 12 on the encoder arbiters belong to JPEG. */
            unsigned int index = j + (eng->encoder && j >= 7 ? 6 : 0);
            assert(fdt32_to_cpu(ports[j * 2 + 1]) == ((eng->larb << 5) | index));
        }
    }
    puts("Verified codec resources and interrupts against LK and checked all 53 IOMMU ports.");
}

static void check_video_smi(const void *stock, const void *board)
{
    unsigned int seen = 0;
    unsigned int expected = (1U << 4) | (1U << 5) | (1U << 7) | (1U << 8);
    int cam = fdt_node_offset_by_compatible(board, -1, "mediatek,mt6885-camsv");
    if (cam >= 0) {
        int stock_cam = fdt_node_offset_by_compatible(stock, -1, "mediatek,camsv1");
        compare_property(stock, stock_cam, board, cam, "reg", 16);
        compare_property(stock, stock_cam, board, cam, "interrupts", 12);
        int len;
        const fdt32_t *io = fdt_getprop(board, cam, "iommus", &len);
        assert(io && len == 2 * sizeof(*io));
        int mm = fdt_node_offset_by_phandle(board, fdt32_to_cpu(io[0]));
        assert(mm >= 0 && !fdt_node_check_compatible(board, mm, "mediatek,mt6885-iommu-mm"));
        assert(fdt32_to_cpu(io[1]) == ((14U << 5) | 3U));
        expected |= 1U << 14;
    }
    int node = -1;

    while ((node = fdt_node_offset_by_compatible(board, node, "mediatek,mt6893-smi-larb")) >= 0) {
        int len;
        const fdt32_t *id = fdt_getprop(board, node, "mediatek,larb-id", &len);
        assert(id && len == sizeof(*id));
        unsigned int n = fdt32_to_cpu(*id);
        if (n < 2) continue;
        assert(n < 32 && (expected & (1U << n)));
        assert(!(seen & (1U << n)));
        seen |= 1U << n;
        char name[40];
        snprintf(name, sizeof(name), "mediatek,smi_larb%u", n);
        int source = fdt_node_offset_by_compatible(stock, -1, name);
        compare_property(stock, source, board, node, "reg", 16);
        compare_property(stock, source, board, node, "interrupts", 12);
        compare_property(stock, source, board, node, "mediatek,larb-id", 4);
        int common = provider(board, node, "mediatek,smi");
        /* OPPO smi_port.h maps LARB4 and LARB8 to MDP common ports 2 and 3. */
        int orig = fdt_path_offset(stock, n == 4 || n == 8 ?
                                   "/mdp_smi_common@1f002000" : "/smi_common@1411f000");
        compare_property(stock, orig, board, common, "reg", 16);
        const fdt32_t *port = fdt_getprop(board, node, "mediatek,comm-port-id", &len);
        assert(port && len == sizeof(*port) && fdt32_to_cpu(*port) == (n == 14 ? 6 : n < 7 ? 2 : 3));
    }
    assert(seen == expected);
    puts("Verified four codec LARBs and both SMI common routes against OPPO.");
    if (cam >= 0)
        puts("Verified CAMSV0, LARB14 and the multimedia IOMMU route.");
}

static void check_clocks(const void *stock, int a, const void *board, int b, int count)
{
    int l, r;
    const fdt32_t *left = fdt_getprop(stock, a, "clocks", &l);
    const fdt32_t *right = fdt_getprop(board, b, "clocks", &r);
    assert(left && right && l == count * 8 && r == l);
    for (int i = 0; i < count; i++) {
        int pa = fdt_node_offset_by_phandle(stock, fdt32_to_cpu(left[i * 2]));
        int pb = fdt_node_offset_by_phandle(board, fdt32_to_cpu(right[i * 2]));
        compare_property(stock, pa, board, pb, "reg", 16);
        unsigned int x = fdt32_to_cpu(left[i * 2 + 1]);
        unsigned int y = fdt32_to_cpu(right[i * 2 + 1]);
        /* Mainline APDMA (73) also votes its AP_DMA_PS parent (31). */
        if (x == 31) assert(y == 73 || y == 31);
        else assert(x == y);
    }
}

static void check_pmif(const void *stock, const void *board)
{
    int a = fdt_path_offset(stock, "/spmi@10027000");
    int b = fdt_path_offset(board, "/soc/spmi@10027000");
    int l, r;
    const fdt32_t *regs = fdt_getprop(stock, a, "reg", &l);
    const fdt32_t *mapped = fdt_getprop(board, b, "reg", &r);
    assert(regs && mapped && l == 48 && r == 32);
    /* The firmware owns the intervening PMIF MPU window. */
    assert(!memcmp(regs, mapped, 16) && !memcmp(regs + 8, mapped + 4, 16));
    const fdt32_t *channel = fdt_getprop(stock, a, "ap_swinf_no", &l);
    assert(channel && l == 4 && fdt32_to_cpu(*channel) == 2);
    assert(!fdt_node_check_compatible(board, b, "mediatek,mt6873-spmi"));
    assert(!strcmp(fdt_getprop(board, b, "status", NULL), "okay"));
    const fdt32_t *clocks = fdt_getprop(stock, a, "clocks", &l);
    const fdt32_t *inputs = fdt_getprop(board, b, "clocks", &r);
    assert(clocks && inputs && l == 64 && r == 24);
    const char *names[] = { "pmif_sys_ck", "pmif_tmr_ck", "spmimst_clk_mux" };
    for (int i = 0; i < 3; i++) {
        int j = fdt_stringlist_search(stock, a, "clock-names", names[i]);
        assert(j >= 0 && j < 8 && fdt_stringlist_search(board, b, "clock-names", names[i]) == i);
        int x = fdt_node_offset_by_phandle(stock, fdt32_to_cpu(clocks[j * 2]));
        int y = fdt_node_offset_by_phandle(board, fdt32_to_cpu(inputs[i * 2]));
        compare_property(stock, x, board, y, "reg", 16);
        /* CLK_TOP_SPMI_MST_SEL changed ID between the two bindings. */
        if (i == 2)
            assert(fdt32_to_cpu(clocks[j * 2 + 1]) == 253 && fdt32_to_cpu(inputs[5]) == 148);
        else
            assert(clocks[j * 2 + 1] == inputs[i * 2 + 1]);
    }
    for (int id = 6; id <= 7; id++) {
        char name[24];
        snprintf(name, sizeof(name), "mt6315@%d", id);
        int x = fdt_subnode_offset(stock, a, name);
        snprintf(name, sizeof(name), "pmic@%d", id);
        int y = fdt_subnode_offset(board, b, name);
        const fdt32_t *src = fdt_getprop(stock, x, "reg", &l);
        const fdt32_t *dst = fdt_getprop(board, y, "reg", &r);
        assert(src && dst && l >= 8 && r == 8 && !memcmp(src, dst, 8));
        assert(fdt32_to_cpu(dst[0]) == id && !dst[1]);
        assert(!fdt_node_check_compatible(board, y, "mediatek,mt6315-regulator"));
    }
    puts("Verified PMIF windows, AP channel 2, three clocks and MT6315 USIDs 6 and 7.");
}

static void check_buses(const void *stock, const void *board, int v2)
{
    int a = -1, seen = 0;
    while ((a = fdt_node_offset_by_compatible(stock, a, "mediatek,i2c")) >= 0) {
        int len;
        const fdt32_t *id = fdt_getprop(stock, a, "id", &len);
        assert(id && len == 4);
        unsigned int n = fdt32_to_cpu(*id);
        assert(n < 14 && !(seen & (1 << n)));
        seen |= 1 << n;
        const fdt32_t *reg = fdt_getprop(stock, a, "reg", &len);
        assert(reg && len == (n < 10 ? 32 : 16));
        char name[48];
        snprintf(name, sizeof(name), "/soc/i2c@%x", fdt32_to_cpu(reg[1]));
        int b = fdt_path_offset(board, name);
        compare_property(stock, a, board, b, "reg", len);
        compare_property(stock, a, board, b, "interrupts", 12);
        check_clocks(stock, a, board, b, n < 10 ? 2 : 1);
        if (n == 1) {
            /* GPIO118/119 carry the sensor hub's I2C signals. */
            assert(!strcmp(fdt_getprop(board, b, "status", NULL), "disabled"));
            assert(!fdt_getprop(board, b, "pinctrl-0", NULL));
            continue;
        }
        if (n >= 10) {
            assert(!fdt_node_check_compatible(board, b, "mediatek,mt6885-i2c-fifo"));
            assert(!strcmp(fdt_getprop(board, b, "status", NULL), "disabled"));
            continue;
        }
        compare_property(stock, a, board, b, "clock-frequency", 4);
        int shared = fdt_getprop(stock, a, "ch_offset_default", NULL) != NULL;
        assert(!fdt_node_check_compatible(board, b, shared ? "mediatek,mt6885-i2c-multi" :
                                                            "mediatek,mt6885-i2c"));
        int pins = fdt_subnode_offset(board, provider(board, b, "pinctrl-0"), "pins");
        const fdt32_t *mux = fdt_getprop(board, pins, "pinmux", &len);
        assert(mux && len == 8);
        for (int i = 0; i < 2; i++) {
            const fdt32_t *gpio = fdt_getprop(stock, a, i ? "sda-gpio-id" : "scl-gpio-id", &len);
            assert(gpio && len == 4 && fdt32_to_cpu(mux[i]) == ((fdt32_to_cpu(*gpio) << 8) | 1));
        }
    }
    assert(seen == 0x3fff);
    puts("Verified 14 I2C register sets, wrapper clocks, interrupts and nine AP pin pairs against LK.");
    if (!v2) return;
    for (int i = 0; i < 2; i++) {
        a = fdt_path_offset(stock, i ? "/gce_mbox_m@10318000" : "/gce_mbox@10228000");
        int b = fdt_path_offset(board, i ? "/soc/mailbox@10318000" : "/soc/mailbox@10228000");
        compare_property(stock, a, board, b, "reg", 16);
        compare_property(stock, a, board, b, "interrupts", 12);
        compare_property(stock, a, board, b, "#mbox-cells", 4);
        compare_property(stock, a, board, b, "default_tokens", 14);
        check_clocks(stock, a, board, b, 2);
    }
    puts("Verified both GCE mailboxes, timer clocks and initial tokens against LK.");
}

int main(void) {
    static unsigned char lk[2097152], orig[2097152];
    int n = fread(lk, 1, sizeof(lk), stdin);
    assert(!fdt_check_header(lk) && fdt_totalsize(lk) <= n);
    memcpy(orig, lk, n);
    reno5pro_fixup_fdt(lk);
    assert(!fdt_check_header(lk) && fdt_totalsize(lk) <= n);
    printf("Packed LK handoff %u bytes, workspace %zu bytes\n", fdt_totalsize(lk), sizeof(board));
    assert(!fdt_node_check_compatible(lk, 0, "oppo,cph2201"));
    int r = fdt_path_offset(orig, "/reserved-memory"), count=0, node;
    int dst = fdt_path_offset(lk, "/reserved-memory");
    fdt_for_each_subnode(node, orig, r) {
        int a, b;
        const void *p = fdt_getprop(orig, node, "reg", &a);
        if (!p) continue;
        int j = fdt_subnode_offset(lk, dst, fdt_get_name(orig, node, NULL));
        const void *q = fdt_getprop(lk, j, "reg", &b);
        assert(q && a == b && !memcmp(p,q,a));
        if (fdt_getprop(orig, node, "no-map", NULL)) assert(fdt_getprop(lk,j,"no-map",NULL));
        count++;
    }
    for (int i=0; i<3; i++) {
        const char *name = i==0 ? "reg" : (i==1 ? "linux,initrd-start" : "linux,initrd-end");
        int a,b;
        const void *p=fdt_getprop(orig,fdt_path_offset(orig,i?"/chosen":"/memory"),name,&a);
        const void *q=fdt_getprop(lk,fdt_path_offset(lk,i?"/chosen":"/memory"),name,&b);
        assert(p && q && a==b && !memcmp(p,q,a));
    }
    int v2 = fdt_path_offset(lk, "/display-subsystem") >= 0;
    const char *path = v2 ? "/display-subsystem" : "/soc/display-refresh@1400e000";
    int dsi = fdt_path_offset(lk, path);
    const char *status = fdt_getprop(lk, dsi, "status", NULL);
    assert(status && !strcmp(status, "okay"));
    assert(fdt_node_offset_by_compatible(lk, -1, "simple-framebuffer") < 0);
    if (fdt_path_offset(lk, "/soc/consys@18000000") >= 0)
        check_radios(orig, lk);
    int has_modem = fdt_path_offset(lk, "/soc/modem@10209000") >= 0;
    if (has_modem)
        check_modem(orig, lk);
    check_pmif(orig, lk);
    check_buses(orig, lk, v2);
    if (v2) {
        check_video_smi(orig, lk);
        if (VERIFY_VIDEO)
            check_codec_engines(orig, lk);
        assert(fdt_path_offset(lk, "/soc/display-refresh@1400e000") < 0);
        assert(fdt_node_offset_by_compatible(lk, -1, "oppo,cph2201-ana6705") >= 0);
        int cnt = 0, comp;
        fdt_for_each_subnode(comp, lk, dsi) {
            int bytes;
            const char *name = fdt_getprop(lk, comp, "compatible", NULL);
            const void *reg = fdt_getprop(lk, comp, "reg", &bytes);
            int source = -1;
            assert(name && reg && bytes == 16);
            while ((source = fdt_node_offset_by_compatible(orig, source, name)) >= 0) {
                const void *raw = fdt_getprop(orig, source, "reg", &bytes);
                if (!raw || bytes != 16 || memcmp(raw, reg, 16)) continue;
                const void *irq = fdt_getprop(lk, comp, "interrupts", &bytes);
                if (irq) {
                    assert(bytes == 12);
                    raw = fdt_getprop(orig, source, "interrupts", &bytes);
                    assert(raw && bytes == 12 && !memcmp(raw, irq, 12));
                }
                break;
            }
            assert(source >= 0);
            cnt++;
        }
        printf("Verified %d downstream display register ranges against LK.\n", cnt);
        assert(cnt == 30);
        assert(fdt_getprop(lk, fdt_path_offset(lk, "/chosen"), "atag,videolfb", NULL));
    } else {
        int mutex = fdt_node_offset_by_compatible(orig, -1, "mediatek,mt6885-disp-mutex");
        int mlen, dlen;
        const void *mreg = fdt_getprop(orig, mutex, "reg", &mlen);
        const fdt32_t *dreg = fdt_getprop(lk, dsi, "reg", &dlen);
        assert(mreg && dreg && mlen == 16 && dlen == 80 && !memcmp(mreg, dreg + 4, 16));
        assert(fdt32_to_cpu(dreg[17]) == 0x784fc000 && fdt32_to_cpu(dreg[19]) == 0x9f6000);
    }
    int len;
    const unsigned char *fuses = fdt_getprop(orig, fdt_path_offset(orig, "/chosen"),
                                             "atag,devinfo", &len);
    assert(fuses && len >= 209 * 4);
    assert(!fdt_getprop(lk, fdt_path_offset(lk, "/chosen"), "atag,devinfo", NULL));
    for (int i = 0; i < 2; i++) {
        int tc = fdt_node_offset_by_compatible(lk, -1, i ? "mediatek,mt6893-lvts-ap" :
                                                           "mediatek,mt6893-lvts-mcu");
        const unsigned char *cal = fdt_getprop(lk, tc, "mediatek,lvts-calibration", &len);
        assert(cal && len == 88 && !memcmp(cal, fuses + 117 * 4, 16));
        assert(!memcmp(cal + 16, fuses + 191 * 4, 72));
    }
    int dvfsrc = fdt_path_offset(lk, "/soc/system-controller@10012000");
    int dramc = fdt_node_offset_by_compatible(orig, -1, "mediatek,mt6885-dramc");
    assert(dvfsrc >= 0 && dramc >= 0);
    const fdt32_t *bin = fdt_getprop(lk, dvfsrc, "mediatek,vcore-bin", &len);
    assert(bin && len == 4 && fdt32_to_cpu(*bin) == (get_unaligned_le32(fuses + 135 * 4) & 7));
    const void *rates = fdt_getprop(orig, dramc, "freq_step", &len);
    assert(rates && len == 28);
    const void *trained = fdt_getprop(lk, dvfsrc, "mediatek,dram-rates", &len);
    assert(trained && len == 28 && !memcmp(trained, rates, len));
    puts("Verified the VCORE bin and seven DRAM rates against LK.");
    memcpy(lk, orig, n);
    assert(!fdt_nop_property(lk, dramc, "freq_step"));
    reno5pro_fixup_fdt(lk);
    dvfsrc = fdt_path_offset(lk, "/soc/system-controller@10012000");
    assert(dvfsrc >= 0 && !fdt_getprop(lk, dvfsrc, "mediatek,dram-rates", NULL));
    assert(!fdt_getprop(lk, dvfsrc, "mediatek,vcore-bin", NULL));
    if (has_modem) {
        memcpy(lk, orig, n);
        assert(!fdt_nop_property(lk, fdt_path_offset(lk, "/md_attr_node"),
                                 "mediatek,md_drdi_rf_set_idx"));
        reno5pro_fixup_fdt(lk);
        int modem = fdt_path_offset(lk, "/soc/modem@10209000");
        assert(modem >= 0 && !strcmp(fdt_getprop(lk, modem, "status", NULL), "disabled"));
        assert(!fdt_getprop(lk, modem, "memory-region", NULL));
    }
    /* An unknown panel must leave DSI alone. */
    memcpy(lk, orig, n);
    assert(!fdt_nop_property(lk, fdt_path_offset(lk, "/chosen"), "atag,videolfb"));
    assert(!fdt_nop_property(lk, fdt_path_offset(lk, "/chosen"), "atag,devinfo"));
    reno5pro_fixup_fdt(lk);
    dvfsrc = fdt_path_offset(lk, "/soc/system-controller@10012000");
    assert(dvfsrc >= 0 && !fdt_getprop(lk, dvfsrc, "mediatek,dram-rates", NULL));
    assert(!fdt_getprop(lk, dvfsrc, "mediatek,vcore-bin", NULL));
    int tc = fdt_node_offset_by_compatible(lk, -1, "mediatek,mt6893-lvts-ap");
    assert(!strcmp(fdt_getprop(lk, tc, "status", NULL), "disabled"));
    dsi = fdt_path_offset(lk, path);
    status = fdt_getprop(lk, dsi, "status", NULL);
    assert(status && !strcmp(status, "disabled"));
    printf("Matched %d hardware reservations, memory and initrd bounds.\n",count);
    assert(count > 0);
    return 0;
}
C
} >.work/check.c
cp "$build/arch/arm64/kernel/reno5pro-board.dtb" .work/
(cd .work; ld -r -b binary reno5pro-board.dtb -o data.o)
video=0
if [[ $RENO_DTB == *-video || $RENO_DTB == *-multimedia ]]; then
    video=1
fi
cc -o .work/check-handoff -DVERIFY_VIDEO="$video" -Wl,-z,noexecstack -I"$lib" .work/check.c .work/data.o \
    "$build"/scripts/dtc/libfdt/*.o
.work/check-handoff <.work/device/live.dtb
