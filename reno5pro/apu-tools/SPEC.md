# MT6885 APU specification and implementation notes

This reference describes the MT6885 and MT6889 Linux port using matching
vendor source and device-owned test inputs. It is an incomplete engineering
reference. Unverified entries remain unverified silicon capabilities.

## Hardware and current implementation

| Item | Description | Validation |
| --- | --- | --- |
| APU generation | APU 3.0 | Vendor platform designation |
| MDLA command format | 1.5 | Device runtime selects its v1.5 callbacks for MT6885 |
| MDLA instances | Two in vendor layout | MDLA0 tested, MDLA1 disabled, fuse availability unverified |
| VPU | Three firmware-driven cores | VPU0 boot, mailbox and fixed loader tested, VPU1 and VPU2 disabled |
| Command size | 448 bytes | Vendor header and two working reference workloads |
| MDLA0 | Configuration 0x19034000, command bank 0x19036000, SPI 413 | Fixed workloads pass |
| MDLA1 | Configuration 0x19038000, command bank 0x1903a000, SPI 414 | Disabled |
| EDMA0 | 0x19027000, SPI 415 | Exact 64 KiB copy passes |
| RPC | 0x190f0000 | Power cycles and idle shutdown tested |
| South APU IOMMU | 0x19010000, SPI 393 | Shared translations and runtime PM tested |
| North APU IOMMU | 0x19015000, SPI 398 | Shared translations and runtime PM tested |
| Initial clocks | 26 MHz | Bring-up configuration, tuning pending |
| General inference | Unavailable | No arbitrary model or command submission interface |

The reported engine mask identifies driver instances. It does not establish
fuse availability or aggregate throughput. No TOPS figure or general datatype
coverage is advertised.

## Vendor implementation map

Paths are relative to the project workspace.

- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/power/2.0/mt6885/`
  provides RPC sequencing, rail selection and clock dependencies.
- `android_kernel_oppo_mt6889/drivers/clk/mediatek/clk-mt6885-apu.c` and
  `clk-gate.c` describe gate banks and engine clocks during power-down.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/mdla/old_arch/mt6885/`
  provides command-register offsets, interrupts, AXI controls and reset setup.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/mdla/old_arch/2.1/`
  contains request scheduling and command management.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/mnoc/mt6885/mnoc_hw.c`
  describes the paired IOMMUs and EMI-specific fault-protection allocation.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/edma/`
  describes EDMA registers and external descriptors.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/reviser/`
  describes protected address boundaries and engine contexts.
- `android_kernel_oppo_mt6889/drivers/misc/mediatek/apusys/midware/1.1/`
  contains the vendor APUSYS ABI and memory handling.
- `android_kernel_oppo_mt6889/arch/arm64/boot/dts/mediatek/mt6885.dts`
  supplies the vendor device layout.

The directory named `mdla/old_arch/2.1` does not establish an MDLA 2.1
command format. The device runtime selects v1.5 callbacks, and the newer
vendor kernel routes MT6885 through its v1_x platform driver. The native
metadata reports 0x0105. The separately read silicon revision is 0x00000100.

## Native Linux design

The implementation uses common clocks, generic power domains, regulators,
DMA APIs, IOMMU APIs and runtime PM. An opt-in device tree enables testing.
The ordinary release profile leaves this path disabled.

Engine power-up precedes register access. Engine clocks must remain
available through RPC shutdown. Uncertain DMA completion retains mappings
and power references until reboot. Bind and unbind controls are suppressed
while timeout recovery remains incomplete.

The native character device is `/dev/apusys` for MDLA0. A future MDLA1
instance can use `/dev/apusys-mdla1`. Initial mode is 0600. General model
compilation, imported buffers, scheduling and camera integration remain
unfinished. VPU firmware startup needs a separate loader and mailbox path.

## Paired APU memory translation

The south and north M4Us both serve interleaved EMI traffic and require the
same page table. Code, data, VLM backing and reserved-data IOVA regions are
allocation classes within that shared table. They do not select separate
hardware IOMMUs. The APU address space covers 0x300000000–0x3ffffffff.

The first implementation initialized only the north M4U. Completion
interrupts arrived, but large output regions retained their initial values.
Cache changes, alternate backing addresses and timing changes did not fix
the corruption. An independent EDMA copy reproduced missing blocks within
a 64 KiB transfer, while its descriptor read back correctly.

Initializing both units corrected both engines. Each engine has runtime
power links to both IOMMUs. TLB invalidation reaches each active unit.
Fault-protection buffers follow the EMI dispatch rule read through the
memory-configuration syscon at 0x10002000, offset 0x50.

Diagnostic 245 first passed EDMA and the 2 MiB MDLA comparison. Cleaned
build 246 additionally passed the 31,744-byte depthwise comparison, then
20 sequential cycles of all three tests and five concurrent MDLA/EDMA
cycles. All compared bytes matched. Both IOMMUs and engines returned to
runtime suspend. These results establish fixed-workload execution.

## Native ABI

The ABI version is 1. Structures use fixed-width integers and aligned
64-bit members. Reserved response fields are zero. The installed C header
is the authoritative layout.

| Request | Response size | Hardware activity |
| --- | --- | --- |
| `MT6885_APU_GET_INFO` | 64 bytes | Cached metadata only |
| `MT6885_APU_POWER_TEST` | 16 bytes | Resume, revision read, suspend |
| `MT6885_APU_DMA_TEST` | 16 bytes | Coherent allocation and page-table checks |
| `MT6885_APU_SELFTEST` | 32 bytes | Fixed depthwise execution and comparison |
| `MT6885_APU_SELFTEST_MAXPOWER` | 32 bytes | Fixed convolution execution and comparison |
| `MT6885_APU_RUN_FIXED_MODEL` | 64 bytes | Synchronous I/O for one of two verified model images |

Hardware tests require `CAP_SYS_ADMIN` and are serialized. Unsupported
requests return `ENOTTY`. Vendor Android APUSYS ioctls are unsupported.
The general-inference capability remains clear. A hardware revision is
valid only when its capability bit is set.

The self-test capability reports the diagnostic entry point. Success also
requires an interrupt, completed command identifier 1, the expected byte
count and zero mismatches. An interrupt alone cannot pass the test.

The root-only EDMA diagnostic is a read from
`/sys/kernel/debug/19027000.dma-controller/copy_test`. It submits a single
fixed external descriptor with a deterministic source pattern. A successful
read returns 65536 after every destination byte matches. This is not a
general DMAengine interface.

## Private test data

The extractor reads two fixed unit-test vectors from the device-owned
`libmdla_ut.so` using ELF symbols and load mappings. It never executes that
library. Files and proprietary binaries remain private and untracked.

| Vector | File bytes | Compared output bytes | Firmware path |
| --- | --- | --- | --- |
| Depthwise | 593824 | 31744 | `mediatek/mt6885/mdla-depthwise.vec` |
| Convolution | 5065828 | 2097152 | `mediatek/mt6885/mdla-maxpower.vec` |

The kernel checks exact file sizes and SHA-256 values before power-up. It
allocates coherent DMA memory, copies fixed sections and patches only the
known addresses, command ID and completion controls. No user addresses or
arbitrary command buffers are accepted. The wait is bounded to two seconds.
On timeout or uncertain completion, buffers and power remain held and the
engine rejects further work until reboot.

## Compiled-model container investigation

The older device runtime accepts a low 12-bit magic of 0xd1a and a 20-bit
format field of 0x314af in the first little-endian 64-bit word. The separate
runtime.5 library expects format 0x33f42. These formats must remain distinct.
The new read-only inspector supports the first format only.

The container serializes graph and section counts, section metadata,
relocation records, buffer descriptions, tensor descriptions, I/O bindings
and keyed payload ranges. Counts and integer fields are little-endian.
Mixed-size records are packed in the stream. Payload spans are checked
against the entire file and tensor spans against their declared buffers.
Unknown metadata retains numeric labels pending semantic validation.

Both private camera models are 4,893,639 bytes and parse to exact end of
file. Each has one graph section, 128 buffer descriptions, 169 tensors,
254 relocations and 123 payloads. The command payload has 32,704 bytes,
matching 73 records of 448 bytes. Their inputs are 1×256×256×3, with outputs
1×90×120×22 and 1×120×90×22. The payload order and command key differ.

No code from the proprietary runtime is executed by this inspector.
Datatype/quantization interpretation and independent numerical validation
remain unfinished. Fixed hardware submission is described below. Container parsing cannot
establish numerical correctness or camera acceleration.

The candidate relocation audit finds tag 2 in all 254 records. Shifting each
reference right by three selects a known tensor or payload ID. Command
locations are unique, four-byte aligned and in range. Their offsets within
448-byte records are 0x0, 0x4, 0x8, 0x54, 0xb4 and 0xd8. Each second field
is smaller than the candidate target extent. These relationships support
the native offline loader, with hardware execution still unverified.
Both command streams have sequential IDs 1–73 and completion enabled only
on the final record.


### Address relocation and native staging

The matching runtime's address-patching routine at ELF virtual offset
0xd8c98 copies `1 << (token & 7)` bytes. It looks up `token >> 3`,
resolves a backing-buffer address, adds the tensor's offset and the signed
32-bit second record field, then patches the command at the first record
field. The vtable helper selects a device-visible address. Analysis uses
PT_LOAD mappings and the Ghidra image base separately from ELF offsets.

All 123 payload IDs in each camera model resolve to tensors, and each
payload length equals its tensor length. Constant buffers and the command
buffer have complete initial payloads. Inputs, outputs and scratch storage
have no initial payload. Multiple scratch tensors share backing allocations.
The offline loader preserves those aliases instead of allocating each tensor
separately. It preserves existing command control fields.

The native loader builds 4 KiB-aligned backing-buffer layouts and applies
four-byte address relocations in a simulated APU aperture. It bounds the
staging allocation, checks I/O views, rejects overlapping initial payloads,
and supports signed addends only within their backing buffer. The supported
metadata and address-field offsets are an explicit subset. It does not
assume that every structurally valid model is executable.

Both complete camera images match an independent reference byte-for-byte
at simulated bases 0x300000000 and 0x310000000. Unit tests also cover signed
addend underflow, allocation limits, missing constants, invalid I/O bindings,
unknown relocation widths and command-control patch attempts. The load
check neither invokes the proprietary runtime nor accesses hardware.


## Multi-command completion

The fixed chain test places 73 depthwise commands in one allocation and
assigns each a page-separated output. Software-command IDs are 1–73. Only
the last command enables the completion interrupt. The command count goes
to CDMA2, while the submission sequence number goes to CDMA3 and is checked
through CDMA4. FIN3 is checked against the final software-command ID. These
values must remain distinct for streams containing multiple commands.

The root-only debugfs file
`/sys/kernel/debug/19036000.accelerator/chain_test` returns 2317312 only
when all output bytes match, the final ID is 73 and there is one completion
interrupt. It uses the existing allowlisted depthwise vector and a fixed
command count. No additional ioctl or arbitrary command interface is added.
Diagnostic 248 passed the chain, then ten concurrent chain/EDMA cycles,
followed by the existing power, mapping and numerical checks. An inherited
descriptor with privileges dropped returns EPERM. Both engines and IOMMUs
return to runtime suspend. This establishes tested multi-command submission,
with complete-model numerical validation still pending.


## Complete model execution diagnostic

The native exporter creates an internal test image beginning with
`MTKMDL15`. Ten little-endian 32-bit fields describe version, arena bytes,
command offset and bytes, input offset and bytes, output offset and bytes,
relocation count and payload offset. Sixteen reserved bytes complete a
64-byte header. Four-byte absolute arena patch locations follow, with the
arena starting at the next 4 KiB boundary. Addresses are prepared at the
simulated base 0x300000000, so each stored low word is an arena offset.

Both known images contain a 7,606,272-byte arena, 254 patch locations and
73 command records. The kernel validates the entire image digest before
power-up, copies it into coherent DMA memory and rebases only those known
locations. The original inter-command wait and completion flags remain
intact. Only these two images are accepted. This format is diagnostic and
may change without becoming an ioctl ABI.

Root-only `model_test` and `model_landscape_test` debugfs files run three
passes using synthetic inputs. Completion IDs and interrupt counts are
checked separately from output content. The first and third passes require
all 237,600 output bytes to match despite different initial output patterns.
The second input must change the output. Diagnostic 249 passes both models
and five repeated pairs with concurrent EDMA, then returns both engines
and IOMMUs to runtime suspend. Device-read output digests remain identical
across allocations and power cycles. Corrupted images fail before submission.

The input descriptor has logical dimensions 1×256×256×3, element strides
1024, 262144 and 4, and a 262,144-byte allocation. The output allocation has
237,600 bytes and 22 channels. Matching runtime size and dimension routines
confirm how the three stride fields describe padded height, width and
channels. Exact quantization semantics and an independent numerical
reference remain required before using this model for camera processing.


## Fixed-model I/O ABI

`MT6885_APU_RUN_FIXED_MODEL` is `_IOWR(0xb7, 5, struct mt6885_apu_model_run)`.
The 64-byte structure has model ID and flags at offsets 0 and 4, aligned
64-bit input and output user pointers at 8 and 16, byte counts at 24 and 28,
elapsed nanoseconds at 32, completed ID and interrupt count at 40 and 44,
and four reserved words at 48. Flags, result fields and reserved words must
initially be zero. IDs 1 and 2 select the portrait and landscape images.
Exact input and output lengths are 262,144 and 237,600 bytes.

The kernel copies input into private coherent memory before submission.
It returns output only after validating the final command ID and completion.
User input and output may overlap because the input is snapshotted first.
No user command stream, command address, DMA mapping or caller-selected
relocation table is accepted. The model image must match its fixed digest.
`CAP_SYS_ADMIN` is checked for every request, including inherited file
descriptors. Requests serialize with diagnostics and each other.

Malformed requests return EINVAL, inaccessible user memory returns EFAULT,
and callers without the capability receive EPERM. A completed DMA followed
by an output-copy fault releases memory and suspends normally. Uncertain
hardware completion retains DMA backing and power until reboot. The
fixed-model capability is independent of general-inference capability.
Only native AArch64 userspace has been exercised on the device.


## VPU boot ELF layout

The code-data area of `cam_vpu1` starts after its VPU metadata header. Its
code-segment offsets are relative to that area. It contains three 32-bit,
little-endian Xtensa executables with reset entries 0x7da00000, 0x7e300000
and 0x7ec00000. Each has 35 program headers, including 14 nonempty PT_LOAD
entries. Ten contain file bytes and agree with the partition code table.
Four describe zero-initialized memory omitted from that table.

Per-core staging allocates a 1 MiB reset window, a 3 MiB main window,
256 KiB local data bank at 0x7ff00000 and 192 KiB local instruction bank
at 0x7ff40000. The local addresses alias separately within each core, so
those banks remain separate images. Pure BSS and segment tails initialize
to zero. Executable entry bytes must belong to an initialized load segment.

The main executable images are not all page-aligned within the partition.
The offline loader resolves them by their reset entries and cross-checks
all initialized program segments against the partition table. It accepts
one unambiguous executable per described core and caps program-header
counts. Twelve complete staged bank images match a separate pyelftools
reference implementation. No proprietary code is executed by preparation.

Diagnostic 252 adds the fixed-address mappings, paired-IOMMU links,
local-memory transfer, protected VPU context, power and clocks, interrupt
handling and bounded mailbox-ready handshake for VPU0. The other two cores
are prepared offline and remain disabled.


### Local-memory transfer descriptor

A local-memory bundle begins with a little-endian record count. Each
12-byte record holds source offset, local destination address and byte
length. A source offset of 0xffffffff denotes zero-fill. File bytes follow
the complete record table in record order. The allocation rounds up to
4 KiB with zero padding. Pure BSS has no file payload. A mixed load is split
into file-backed and zero-fill records.

The bootstrap bundles each contain two initialized records in 4 KiB.
They match an independent implementation using partition metadata. Pure
BSS remains zero in the staged bank images and is not replayed by the
bootstrap mailbox. That receiver does not interpret zero-fill markers.

For the separate preloaded-algorithm format, six existing descriptors from
`cam_vpu1` and three from `cam_vpu2` confirm
the record headers and allocation sizes exactly. The raw partitions store
local-memory headers separately from ELF segment data, so the header's
allocation length must not be treated as an inline source-file span.
These offline checks precede the successful VPU0 loading and startup
handshake in diagnostic 252. Algorithm execution remains unverified.

The bootloader's reserved VPU region was identified through the live
device tree. No physical-memory dump was taken. A temporary memory-access
build was abandoned before installation. Diagnostic 252 keeps physical
memory access disabled.


## VPU0 boot diagnostic

The initial driver enables VPU0 only. Its control syscon is 0x19030000,
local memories are 0x1d100000 and 0x1d140000, and the interrupt is SPI 419.
The general-data DMA aperture reserves the VPU code range from allocation.
The driver verifies that reservation before mapping aliases at fixed IOVA
0x37da00000 through the shared IOMMU domain. The normal DMA allocation owns
the backing pages, local bundle and 0x12000-byte work area. The program alias
covers 4 MiB of boot code and a 64 KiB algorithm window. All addresses use
boundary 3.

The internal boot image concatenates the fully zero-initialized reset and
main banks with the local bundle, for 4,198,400 bytes. Its SHA-256 is
`b80ceae746a836248cd9f343658103194703c3d2e02c488ecad6b3fe59c388e6`.
The private image is requested as `mediatek/mt6885/vpu0-boot.bin` and checked
before power-up. No firmware is embedded in the source or Arch package.

Protected REVISER calls select VPU0 boundary 3 and context 0 while retaining
MDLA and EDMA boundary fields. The driver stalls and resets the core, selects
the fixed reset vector, supplies local-transfer and work addresses, enables
the completion interrupt and releases the stall. Ready requires INFO17
0x10100 and INFO0 low byte 1. The test waits at most two seconds. After the
interrupt it waits for PWAIT, stalls the core and completes RPC power-down
before unmapping program aliases and freeing the DMA allocation.

The root-only debugfs file `/sys/kernel/debug/1d100000.dsp/boot_test`
returns state, status, interrupt count and elapsed nanoseconds. Each read
requires CAP_SYS_ADMIN, including reads through inherited descriptors.
Uncertain completion retains mappings and backing and blocks further tests
until reboot. An incomplete alias unmap also retains backing. No stable
VPU ioctl or arbitrary firmware interface is introduced.

Ten concurrent VPU/MDLA/EDMA cycles pass on diagnostic 252. VPU0 reports
0x10100, status 1 and one interrupt each time, then all engines and IOMMUs
suspend. Corrupt or truncated files are rejected without powering the core.
An unprivileged inherited descriptor returns EPERM. Existing 31 native
MDLA ABI checks also pass. These results establish VPU0 boot and shutdown.
Diagnostic 255 additionally verifies mailbox exchange and fixed algorithm
loading. Algorithm metadata queries and D2D execution remain open.


## Mailbox and fixed loader validation

SET_DEBUG is command 0x40. The driver provides host protocol value
0x18070300 in INFO29 and a microsecond timestamp in INFO23. Firmware
returns 0x21060112 in INFO20. Completion state 0x220100 combines debug-ready,
XOS context-unlock and check-state request flags. INFO0 is ready or idle.
The command runs without a hardware stall, following the XOS command path.

The first command test exposed a real bootstrap-format error. A zero-fill
marker from the offline descriptor encoder was used as a source offset.
The retained firmware log reported LoadProhibited at 0xffc0fffc while
copying the 0x800-byte local BSS range. Boot descriptors now contain only
the two initialized local segments. ELF bank images still include all BSS.
A regression test rejects zero-fill markers in the bootstrap transfer list.

The fixed normal algorithm is the VPU0 `vpu_flo_d2d_kupckuv` executable in
`cam_vpu2`. Its 169,411-byte ELF SHA-256 is
`12c51f322fe1980d268023f16c6c8ae192e2da10bdf0e220e9e0147ac69447ca`.
The exporter validates its program and local-memory banks. The kernel
requests it as `mediatek/mt6885/vpu0-unpack.elf` and validates the entire
file before power-up. General firmware selection remains unavailable.

DO_LOADER is command 1. INFO12 and INFO13 point to the coherent ELF bytes
and their length. Optional entry and clock fields are zero. The reserved
program alias includes 0x37de00000–0x37de0ffff for this algorithm. Completion
state 0x240100 includes loader-ready and context-unlock. The driver compares
the complete 79-byte entry function at 0x37de00790 with ELF offset 0xb30.
One interrupt is required for each command stage. The final idle and RPC
shutdown precede alias removal and DMA release.

Ten mixed loader/MDLA/EDMA cycles pass on diagnostic 255. Existing native
ABI and descriptor-privilege checks also pass, with engines and IOMMUs
suspended afterward. No image-processing request or numerical algorithm
output has been tested. The normal algorithm remains a fixed loader test.

After an uncertain completion, a root-only `fault_work` file can read the
retained bounded work allocation without accessing powered-down registers.
The current allocation is 0x12000 bytes. A control-level message mask is
initialized in its firmware log header. Reading a healthy core's fault
file returns ENODATA. This diagnostic data is not included in packages or
Git history.
