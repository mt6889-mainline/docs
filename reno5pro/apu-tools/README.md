# MT6885 APU native Linux tools

Native Arch Linux diagnostics for the MT6885 and MT6889 APU port use
`/dev/apusys` and glibc. The package has no Android runtime dependency.

**MDLA0 now passes two fixed hardware workloads.** The depthwise test compares
31,744 bytes and the convolution test compares 2,097,152 bytes. EDMA also
passes a 65,536-byte copy. General model loading, model compilation, VPU
execution and camera acceleration remain unfinished.

## Commands

| Command | Purpose |
| --- | --- |
| `sudo mt6885-apu spec` | Report source-defined layout and driver capabilities without powering the engine |
| `sudo mt6885-apu power-test` | Read the silicon revision and check runtime suspend afterward |
| `sudo mt6885-apu dma-test` | Check a 64 KiB allocation against page-table translations |
| `sudo mt6885-apu selftest` | Execute the fixed depthwise workload and compare its output |
| `sudo mt6885-apu selftest-maxpower` | Execute the larger fixed convolution workload once and compare its output |
| `sudo mt6885-apu chain-test` | Submit 73 fixed depthwise commands and compare every separate output |
| `sudo mt6885-apu edma-copy-test` | Copy and verify 64 KiB through EDMA |
| `mt6885-apu-firmware FILE.img ...` | Inspect metadata and algorithm names in device-owned VPU partition dumps |
| `mt6885-apu-vector LIBMDLA_UT.so OUTPUT.vec` | Extract the private depthwise reference vector |
| `mt6885-apu-vector --maxpower LIBMDLA_UT.so OUTPUT.vec` | Extract the private convolution reference vector |

`mt6885-apu-info` is an alias for `mt6885-apu`. The `maxpower` command name
identifies a vendor test vector. It performs one bounded workload and does
not select an overclock or change voltage.

## Diagnostic kernel and private inputs

Hardware tests require the opt-in APU kernel profile. The ordinary release
profile leaves the APU nodes disabled. Only MDLA0 and EDMA0 are enabled in
the tested profile. MDLA1 and all three VPU cores remain disabled.

The vector extractor reads ELF symbols and load mappings without loading or
executing the stock library. Its output is created with mode 0600. Vectors,
firmware, stock binaries and decompilation are excluded from this package
and Git history. The firmware inspector reads metadata only.

For hardware self-tests, supply the extracted files through the Linux
firmware loader as `mediatek/mt6885/mdla-depthwise.vec` and
`mediatek/mt6885/mdla-maxpower.vec`. Initial tests use a RAM-only firmware
directory. Nothing is installed automatically. The kernel checks each
vector's exact length and SHA-256 before powering the engine.

The versioned native ioctl interface exposes metadata, revision, mapping
and fixed-workload diagnostics. It accepts no arbitrary command buffers,
user-managed DMA mappings or vendor Android APUSYS ioctls. The node starts
with mode 0600. Active hardware tests also require `CAP_SYS_ADMIN`.

Each workload has a two-second completion timeout. If completion becomes
uncertain, the driver retains DMA buffers and power references, then
refuses further submissions until reboot. Manual bind and unbind controls
are suppressed. Keep recovery access available during further bring-up.

## Validation

Diagnostic 246 passed 20 sequential cycles of both MDLA tests and EDMA,
followed by five concurrent MDLA/EDMA cycles. Every comparison matched.
Both IOMMUs and both engines returned to runtime suspend. These checks do
not establish sustained performance, energy efficiency or general inference.
The paired IOMMU correction and remaining work are described in `SPEC.md`.

## Package build

Run `makepkg` in this directory on Arch Linux ARM. The recipe invokes
`rustc` directly and needs no registry dependencies. `APU_BIN_DIR` can select
cross-built AArch64 glibc binaries for host packaging. The recipe checks
their machine type and dynamic linker. Keep `TMPDIR`, `BUILDDIR` and
`PKGDEST` within the project workspace.

The package installs its native ABI header at `/usr/include/mt6885-apu.h`.

## Analysis helper

`ApuInterface.java` is a Ghidra script for selected ELF function offsets.
Arguments are an output directory followed by offsets. Check decompilation
against disassembly and matching vendor source. Generated output stays in
the private workspace.

## Compiled-model inspection

The model inspector reads the device runtime's DLA format 0x314af. It checks
bounded counts, lengths, buffer IDs, tensor ranges and complete file
consumption. It reports graph sections, relocation counts, payload ranges
and I/O tensor shapes. Raw metadata and attribute values retain their
uninterpreted numeric form. A payload length divisible by 448 is reported
as a layout match with the MDLA command size. This does not validate the
commands or execute the model.

Two privately extracted camera models parse completely. Each contains 73
448-byte command records, 128 buffers, 169 tensor descriptions and 254
relocations. Both have a 256×256×3 input. Their output shapes differ with
orientation. This is format validation only. Native model execution still
needs relocation, memory-layout and quantization validation.

The parser and offline loader have 27 unit tests, bringing the package total to 51. Proprietary
model payloads remain outside the package and Git history.

The inspector also audits candidate tag-2 references and command-record
completion fields. Both camera models resolve all 254 shifted IDs, have
unique in-range command patch locations, and have sequential IDs 1–73 with
completion enabled only on the final record. The second relocation field
fits within its candidate target in both models. The audit never submits commands.


## Native model load check

Run `mt6885-apu-model --check-load PRIVATE_MODEL.dla` to build an offline
buffer layout, copy constant and command payloads, and relocate command
addresses in ordinary process memory. Both device-owned camera models pass
with 7,606,272 staged bytes, 254 relocated words and 73 command records.
Complete staged images match a separate reference implementation at two
simulated allocation bases. The input file is unchanged and no image is
written to disk by this command.

The supported subset has one fixed-shape type-201 section, known buffer
attributes, complete nonoverlapping constant payloads, matching graph and
section I/O views, and four-byte MDLA address relocations. Staging is capped
at 128 MiB. The loader checks signed addends against backing-buffer bounds,
address-aperture limits, known address fields, command IDs and final
completion signalling. Unknown cases fail explicitly.

The relocation calculation was checked against the matching runtime's
address-patching routine. The low three token bits encode the logarithm of
the copy width. The remaining bits select a tensor ID. The second record
field is a signed 32-bit byte addend. The address is the backing allocation
base plus tensor offset plus that addend.

This command uses a simulated APU address range. It opens no device node,
allocates no DMA mappings and submits no commands. Address preparation does
not establish tensor packing, numerical correctness, command memory-access
bounds or hardware execution. A kernel submission backend and independent
model-output validation are still required.


## Multi-command validation

Diagnostic 248 passes a 73-command depthwise chain using separate output
regions. All 2,317,312 compared bytes match and only the final command
raises a completion interrupt. The submission sequence number remains 1,
while the final software-command identifier is 73. Ten simultaneous
chain/EDMA cycles also pass. Existing power, mapping and single-command
diagnostics still pass, and both engines and IOMMUs suspend afterward.
All 51 unit tests also pass as native AArch64 executables on the phone.

The chain diagnostic uses the same digest-checked private depthwise vector.
It accepts no command count or command payload from userspace. Its debugfs
entry requires `CAP_SYS_ADMIN` at read time, including inherited file
descriptors. This verifies long command submission with a known result.
A complete camera model has different operations and dependencies, so its
numerical output still needs separate validation.
