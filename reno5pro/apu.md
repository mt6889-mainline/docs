# MT6885 and MT6889 APU bring-up

## Current status

| Component | Status | Evidence |
| --- | --- | --- |
| Native Arch tools | Working for diagnostics | AArch64 package installed with pacman |
| Native device node | Working for diagnostics | Root-only /dev/apusys, versioned queries |
| Specification report | Working | Source-defined layout and cached hardware revision reported separately |
| MDLA0 power and clocks | Working in the test profile | Diagnostic 225, 20 repeated power cycles, hardware revision 0x00000100 |
| Runtime power-off | Working in those checks | MDLA0 and connection domains returned to off |
| Device removal handling | Working in a focused test | An open descriptor returned ENODEV after unbind, then rebind succeeded |
| DMA and APU IOMMU | Pending | Vendor data path identified, native integration incomplete |
| Interrupt completion | Pending | Register definitions inspected, native execution untested |
| MDLA model execution | Not working yet | No job submission path exposed |
| VPU firmware startup | Not working yet | Partition metadata and algorithm inventory inspected only |
| Camera acceleration | Not implemented | Requires validated execution and a processing pipeline |

These are focused bring-up results. They do not establish inference,
performance, sustained stability, power efficiency or VPU functionality.
MDLA1 and all three VPU cores remain disabled in the test profile.

## Files

- Kernel work is in linux-7.4 on mainline/mt6889.
- The separate kernel configuration is arch/arm64/configs/reno5pro-apu.config.
- The opt-in device tree is mediatek/mt6885-oppo-reno5pro-apu.dtb.
- Native packaging and source are in reno5pro/apu-tools in this repository.
- The source-derived reference and ioctl description are in reno5pro/apu-tools/SPEC.md.
- Private firmware, stock binaries, decompilation, logs and build caches remain
  in .work/npu. No proprietary binaries are committed or packaged.

## Tested image

Diagnostic 225 preserves diagnostic 223's ramdisk, LK DT table and embedded
userspace image. The flash touched only boot through LK fastboot. AVB signature
and payload verification passed. Installed tools are mt6885-apu-tools 0.2.0-1.

Diagnostic 224 exposed a missing engine-clock handoff during RPC power-off.
The initial clock-provider probe could request shutdown before a consumer
enabled the functional clocks. The vendor implementation preserves those
clocks through shutdown. The corrected power driver explicitly ungates the
selected engine for the RPC handshake, and diagnostic 225 passed the repeated
checks without the timeout.

Commands are sudo mt6885-apu spec and sudo mt6885-apu power-test. The former
reads metadata without powering up the engine. The latter performs a runtime
resume, revision read and runtime suspend. Neither runs an inference workload.

## Validation record

Host checks include the arm64 W=1 component build, full kernel and DTB build,
strict checkpatch, binding schema validation, matching C/Rust ioctl layout
assertions and 15 tool unit tests. Phone checks include repeated revision reads,
100 concurrent metadata requests, unsupported command rejection, invalid pointer
handling, vendor ioctl rejection and an open-descriptor unbind/rebind check.
No camera images or model inputs from personal apps were accessed.

The next stages are native data-IOMMU integration, bounded DMA tests,
interrupt-driven command execution with a known depthwise-convolution vector,
and result comparison. General model compilation and camera integration follow
that hardware validation.
