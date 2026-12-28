# How Linux 7.4 boots on the CPH2201

[Overview](README.md) · [Build](build.md) · [Hardware results](hardware.md) · [Tools](reno5pro/README.md)

The OPPO Reno5 Pro 5G tested here is project 20255 with MT6889Z/CZA
silicon. The kernel names much of the hardware MT6885 and reuses MT6893
descriptions for shared register blocks. The board wiring, memory map,
panel identity, firmware and calibration are specific to CPH2201. Paths
in this guide are relative to `linux-7.4/` unless linked to this repository.

## From image to shell

```text
Android boot v2 image on boot
  ├─ original LK device tree table → firmware-selected runtime tree
  ├─ compressed Image → arm64 setup + embedded CPH2201 board tree
  └─ initramfs → /init → Bash on ttyGS0

Runtime tree + embedded board tree
  → import memory, reservations, initrd bounds and calibration
  → select the display path if the panel and framebuffer match
  → probe drivers and start PID 1
  → run timed checks or wait for Bash exit
  → request LK fastboot → restore the original Android boot partition
```

The image uses the original Android boot v2 header layout and DT table.
[pack.py](reno5pro/pack.py) verifies the template and checks that the
compiled board tree occurs once inside the arm64 Image. It adjusts the
text offset in a copy before compression. The handset loads the kernel
at `0x40080000`. Its alignment warning was nonfatal on the recorded boots.
The packer checks that the kernel, ramdisk and firmware tree fit their
load boundaries. [build.sh](reno5pro/build.sh) adds and verifies the AVB
hash footer and writes the image checksum.

## Board selection

The build starts with `arch/arm64/configs/reno5pro_defconfig`. Fragments
in the same directory select the features compiled into the kernel.
`arch/arm64/kernel/reno5pro-board.dts` selects one tree at compile time.
The board sources live in `arch/arm64/boot/dts/mediatek/`.

| Configuration | Board file | Responsibility |
| --- | --- | --- |
| Base | `mt6885-oppo-reno5pro.dts` | Includes `mt6885.dtsi`, `mt6359.dtsi` and the sensor description. Supplies CPH2201 wiring and the LK display path. |
| Base + `reno5pro-v2.config` | `mt6885-oppo-reno5pro-v2.dts` | Extends the base with the dual-pipe display, panel and extended command queue. Enables the NanoHub driver. |
| v2 + `reno5pro-video.config` | `mt6885-oppo-reno5pro-video.dts` | Adds JPEG devices and includes `mt6885-vcodec.dtsi`. Enables ARM32 support for the video service. |
| v2 + `reno5pro-radios.config` | `mt6885-oppo-reno5pro-radios.dts` | Adds connectivity, Bluetooth transport and WLAN resources. |
| Phonewave + `reno5pro-video.config` | `mt6885-oppo-reno5pro-multimedia.dts` | Adds the same JPEG and codec nodes to the radio tree. |

The LK handoff selects the combined tree when both `CONFIG_MTK_COMBO` and
`CONFIG_VIDEO_MEDIATEK_JPEG` are built in. The normal Phonewave build keeps
the radio tree. The video fragment adds a VCU service test and an independent
V4L2 memory-to-memory encoder. Only the encoder programs VENC0. The VCU
command inspector never submits the service's register lists.

## Firmware handoff

The early call in `arch/arm64/kernel/setup.c` invokes
`reno5pro_fixup_fdt()` in `arch/arm64/kernel/reno5pro.c`. Firmware supplies
runtime facts that can vary between boots. Linux supplies the driver nodes.

1. Check the LK header and `mediatek,MT6885` root, then open the embedded
   board tree in a 128 KiB scratch buffer.
2. Copy DRAM ranges and initrd bounds. Preserve fixed reserved-memory
   ranges, `no-map` flags and the FDT reservation table. Size-only vendor
   pools for disabled peripherals are skipped.
3. Preserve the LK log region and translate the recognized pstore region
   to ramoops. Protect the framebuffer beginning at `0x77110000` from
   normal allocation.
4. Enable display only with the expected framebuffer size and Samsung
   ANA6705 identity in `atag,videolfb`. Import the two thermal calibration
   banks from `atag,devinfo` when available.
5. Pack the result and check it fits the original buffer before copying it
   back. A conversion failure leaves the firmware tree intact and logs
   `incomplete LK handoff, keeping vendor FDT`. Investigate this before
   diagnosing individual missing devices.

[check-handoff.sh](reno5pro/check-handoff.sh) uses the saved live FDT and
this same conversion code. See [host validation](validation.md#host-checks-without-flashing)
when changing a board node, memory reservation or profile selector.

## Graphics and display

| Path | Ownership and evidence |
| --- | --- |
| Fixed-mode DRM | `drivers/gpu/drm/sysfb/reno5pro.c` uses LK's existing overlays and compression. Atomic updates copy damaged pixels and request a command-mode transfer through the standard CMDQ mailbox. |
| DRM v2 | `drivers/gpu/drm/mediatek/mediatek_v2/` drives the two display pipes. The extended CMDQ mailbox and downstream SMI implementation serve this path. `drivers/gpu/drm/panel/panel-oppo-ana6705.c` handles panel state, brightness and mode switching. |
| GPU | `drivers/gpu/drm/panfrost/` supports the G77. Tests submit jobs through the render node and check clock and voltage changes. A visible framebuffer alone says nothing about 3D rendering. |

The panel retains an image between transfers. A static console can remain
visible after updates stop. Verify changing text, DSI completion interrupts,
tearing-effect (TE) pulses, vblank cadence and brightness readback together.
Both 60 Hz and 90 Hz use 830 Mbps per lane for command transfers.
See [display details](display-port.md) for registers and mode checks.

## Power, memory and I/O

| Area | Source locations and current boundary |
| --- | --- |
| CPU | `drivers/clk/mediatek/clk-mt6885-mcu.c` parks each cluster on the 26 MHz reference before retuning. The four A77 PLLs switch together. `drivers/cpufreq/mediatek-cpufreq.c` controls voltage and frequency. CPU idle uses PSCI. |
| CPU interconnect | `drivers/devfreq/mtk-cci-devfreq.c` follows the higher of the CPU policies’ required CCI operating points. The A55s and CCI share `6_vbuck3` and `vsram_proc2`. The A77s use `6_vbuck1` and `vsram_proc1`. |
| SPMI | `drivers/spmi/spmi-mtk-pmif.c` uses the MT6873-compatible register layout for MT6885. PMIF at 0x10027000 uses AP channel 2 and the master at 0x10029000. The PMICs use USIDs 6 and 7. |
| DRAM | `drivers/soc/mediatek/mtk-dvfsrc-mt6885.c` checks LK training data and the VCORE bin, programs the SPM policy and reads the physical rate from the DDR PHY. The powersave governor releases the software floor so hardware can arbitrate client requests. |
| Interconnect | `drivers/interconnect/mediatek/mt6885.c` combines peak and average requests in a single active bandwidth bucket. The CCI OPP table uses CPU demand as a proxy and releases its vote at 520 MHz. |
| I²C | `drivers/i2c/busses/i2c-mt65xx.c` uses the AP register bank at offset 0x100 on controllers 2, 4, 8 and 9. These adapters permit up to eight bytes per direction. GPIO118 and GPIO119 remain with the SCP. |
| Multimedia power | `drivers/pmdomain/mediatek/mt6893-pm-domains.h` and `mtk-pm-domains.c` sequence power and shared bus protection. MDP gates must be available for linked codec transitions. |
| Memory clients | `drivers/memory/mtk-smi-downstream.c` manages the v2 local arbiters. `drivers/iommu/mtk_iommu.c` routes codec traffic through the multimedia units. LK scanout retains its physical addressing. |
| Regulators and temperature | MT6315 bucks feed CPU and GPU rails. `drivers/thermal/mediatek/lvts_thermal.c` consumes thermal calibration. `drivers/power/supply/mp2650_charger.c` reports charger settings. Active charging policy remains incomplete. |
| Storage and USB | `drivers/ufs/host/ufs-mediatek.c` handles UFS. `drivers/usb/mtu3/` provides the USB peripheral. PID 1 exposes a RAM image only. Android partitions remain unmounted. |

## Media, connectivity and sensors

- **JPEG** — `drivers/media/platform/mediatek/jpeg/` provides the V4L2 JPEG engines.
- **VCU** — The `mtk-vcu*.c` files handle service messages, DMA buffers and
  diagnostic sessions. Run the DMA test before the ARM32 service claims
  `/dev/vcu`. The probe inspects encoder jobs without mapping hardware
  registers into the service. Decoder sequence headers describe an MT21S
  allocation. Frame processing still needs both decoder stages.
- **VENC0** — `mt6885-venc-v4l2.c` negotiates NV12 and H.264 or HEVC per
  file handle. `mt6885-venc-hw.c` verifies the codec's rate-control firmware,
  sets up the kernel-owned DMA workspace, programs both register banks and
  checks the output before returning it to the caller. The [hardware video
  tests](video.md) exercise this path without the ARM32 service.
- **Radios** — Under `drivers/misc/mediatek/connectivity/`, `conninfra` and
  `connfem` provide shared infrastructure and board configuration. Gen4m
  uses the integrated AXI path in `wlan_drv_gen4m`. Bluetooth uses `bt/`
  and the sibling transport `drivers/misc/mediatek/btif/`. The initramfs
  includes device-specific firmware only in the radio profile.
- **Sensors** — `drivers/iio/common/mt6885-nanohub/` starts the LK-staged
  SCP and requests sensor samples over its firmware interface. The
  [IIO guide](Documentation/iio/mt6885-nanohub.rst) explains units, sample
  caching and the optional calibration record.
- **Audio** — `sound/soc/mediatek/mt8192/mt6885-mt6359.c` connects DL1 to
  the TFA9874 on I²S3 and UL1 to the MT6359 over MTKAIF. The amplifier at
  I²C6 address 0x34 uses GPIO111 for reset and GPIO32, 33 and 35 for bit
  clock, frame sync and audio data. `sound/soc/codecs/tfa9874.c` selects
  the first 16-bit slot and sets TDMSPKG to 6 with boost off. The
  [HiFi profile](phonewave.md#check-the-speaker-and-microphone) mixes stereo
  to mono and captures AIN0 with 12 dB preamp gain. WirePlumber attaches
  the EQ and LV2 limiter to the speaker output in PipeWire.
- **Input** — `drivers/input/touchscreen/s6sy792.c` handles touch. Volume
  keys deliver input events. `drivers/input/misc/aw8697.c` contains the
  haptic driver. It verifies the waveform in RAM on I²C9 before registering force feedback.

## PID 1, logs and restart

[init.c](reno5pro/init.c) mounts devtmpfs, procfs and sysfs, opens the
kernel log and tests Bash, uname and dmesg. It sets up configfs with ACM
and, for Arch, an optional RAM disk. The interactive shell owns `/dev/ttyGS0`.
The host sees `/dev/ttyACM*`. Timed checks run alongside Bash.

`drivers/soc/mediatek/mtk-lk-log.c` uses the low 64 KiB of the recognized
log store, leaving 2 KiB for firmware. The console wraps when full. LK can
relay it to expdb after a warm reboot. `mtk-lk-test.c` handles the optional
`reno5pro_lk_test` command line switch. Its 75-second timer is separate
from PID 1's normal request to reboot into the bootloader. Neither path
restores the Android partition.

## Maintaining the port

The CPU series is on `mainline/mt6889` above the `clean/mt6889` baseline.
Project tools, tests and written material live on `mt6889/docs`.
Binding documents mirror Linux paths under
[Documentation](Documentation/). Headers consumed by the build remain in
`linux-7.4/include/dt-bindings/`. For binding validation use the matching
Linux 7.4 source with the external documents overlaid in a disposable copy.

When adding a profile, update the board selector, DTS Makefile, fragment,
[environment mapping](reno5pro/env.sh), [build checks](reno5pro/build.sh),
[ramdisk](reno5pro/ramdisk.sh), [handoff checks](reno5pro/check-handoff.sh)
and [test target list](reno5pro/test.sh) together. Compare the prior and
new profiles with the same inputs. Keep fixes as separate commits and link
hardware claims to a specific boot and observable result.
