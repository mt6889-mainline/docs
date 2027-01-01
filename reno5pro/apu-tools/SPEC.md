# MT6885 APU specification and implementation notes

This is a source-derived engineering reference for the MT6885 and MT6889
Linux port. It is not a complete MediaTek programming manual. Fields marked
unverified must not be interpreted as working features or measured silicon
capabilities.

## Source-defined hardware

| Item | Source description | Validation |
| --- | --- | --- |
| APU generation | APU 3.0 | Vendor platform designation |
| MDLA IP | MDLA 2.1, two engine instances | Vendor driver layout, per-chip availability unverified |
| VPU | Three firmware-driven cores | Vendor layout, native startup unverified |
| MDLA command | 448 bytes per command | Vendor register header and embedded unit-test command |
| Shared RPC | Connection domain and VPU0/1/2, MDLA0/1 child domains | Native implementation under hardware test |
| MDLA0 | Configuration 0x19034000, command bank 0x19036000, SPI 413 | Source-defined register map |
| MDLA1 | Configuration 0x19038000, command bank 0x1903a000, SPI 414 | Source-defined register map, disabled in test profile |
| RPC | 0x190f0000 | Source-defined register map |
| APU IOMMUs | 0x19010000 and 0x19015000 | Native integration pending |
| Initial clocks | 26 MHz | Deliberate bring-up setting, performance tuning pending |
| Inference | Not exposed | DMA, interrupts and command execution pending |

The driver reports the source-defined physical layout separately from its
exposed engine mask. That mask describes bound driver instances. It does
not establish fuse availability, a successful inference test or aggregate
performance. No TOPS figure or datatype coverage is advertised.

## Vendor implementation map

All paths in this section are relative to the project workspace.

- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/power/2.0/mt6885/`
  contains RPC sequencing, rail selection and clock dependencies.
- `android_kernel_oppo_mt6889/drivers/clk/mediatek/clk-mt6885-apu.c` and
  `clk-gate.c` show gate banks and the vendor policy of preserving engine
  clocks until the power island shuts down.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/mdla/old_arch/mt6885/mdla_hw_reg.h`
  defines command size, interrupt bits, register offsets and AXI controls.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/mdla/old_arch/mt6885/mdla_plat.c`
  implements reset configuration, completion handling and platform resources.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/mdla/old_arch/2.1/`
  contains MDLA request scheduling and command management.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/midware/1.1/`
  contains the vendor APUSYS userspace ABI and memory handling.
- `android_kernel_oppo_mt6889/arch/arm64/boot/dts/mediatek/mt6885.dts`
  supplies addresses, interrupts and the vendor device layout.

The stock MDLA test library contains a depthwise-convolution command,
activation, weights, quantization table and golden output. These private
inputs can provide an execution reference once native memory mappings and
interrupts are implemented. Their presence does not prove the command has
run successfully on this port. They are excluded from the package and Git.

## Native Linux design

The port uses the common clock framework, generic power domains, regulators
and runtime PM. Device-tree nodes opt into the bring-up profile. The normal
release profile keeps the unvalidated APU path disabled.

MDLA power-up precedes engine register access. Shutdown must keep the engine
clocks available for the RPC handshake. A timed-out transition retains its
resources and blocks further transitions until reboot, avoiding an unsafe
supply drop while hardware state is uncertain.

Native DMA and IOMMU integration must precede command submission. Initial
execution should use a fixed, validated test workload and bounded completion
waits. Arbitrary model compilation, imported buffers, scheduling and camera
integration remain later steps. The VPU firmware path is separate from MDLA
command submission and still needs its own loader and mailbox implementation.

## Device interface

The diagnostic driver exposes `/dev/apusys` for MDLA0. An optional MDLA1
instance uses `/dev/apusys-mdla1`. Nodes initially have mode `0600`.
The interface is native Linux ABI version 1. Android vendor ioctls are
unsupported. The installed `mt6885-apu.h` is the ABI definition.

| Query | Request | Response | Hardware activity |
| --- | --- | --- | --- |
| Specification | `MT6885_APU_GET_INFO` | 64-byte `mt6885_apu_info` | Cached metadata only |
| Power test | `MT6885_APU_POWER_TEST` | 16-byte `mt6885_apu_power_test` | Runtime resume, revision read, runtime suspend |

Both structures contain fixed-width 32-bit fields, with no pointers or
architecture-sized members. Reserved response fields are zero. Unsupported
requests return `ENOTTY`. The power test additionally requires
`CAP_SYS_ADMIN`. It is synchronous and serialized against device removal.
A cached hardware revision is valid only when its capability bit is set.
The driver does not advertise the inference capability.

The power test checks a register-access and power-management path. It does
not test execution, DMA isolation, interrupt delivery, output correctness,
performance or power efficiency. Specification output must preserve this
distinction.
