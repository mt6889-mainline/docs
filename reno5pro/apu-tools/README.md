# MT6885 APU native Linux tools

Native Arch Linux diagnostics for the MT6885 and MT6889 APU port use
`/dev/apusys` and glibc. The package has no Android runtime dependency.

**MDLA0 now passes two fixed hardware workloads.** The depthwise test compares
31,744 bytes and the convolution test compares 2,097,152 bytes. EDMA also
passes a 65,536-byte copy. Two complete 73-command models also execute with deterministic, input-dependent
output. VPU0 firmware also boots and returns to runtime suspend. Complete-model
numerical accuracy, general model loading, compilation, VPU algorithms and
camera acceleration remain unfinished.

## Commands

| Command | Purpose |
| --- | --- |
| `sudo mt6885-apu spec` | Report source-defined layout and driver capabilities without powering the engine |
| `sudo mt6885-apu power-test` | Read the silicon revision and check runtime suspend afterward |
| `sudo mt6885-apu dma-test` | Check a 64 KiB allocation against page-table translations |
| `sudo mt6885-apu selftest` | Execute the fixed depthwise workload and compare its output |
| `sudo mt6885-apu selftest-maxpower` | Execute the larger fixed convolution workload once and compare its output |
| `sudo mt6885-apu chain-test` | Submit 73 fixed depthwise commands and compare every separate output |
| `sudo mt6885-apu model-test` | Run three fixed portrait-model passes and check input dependence and repeatability |
| `sudo mt6885-apu model-landscape-test` | Perform the same checks with the landscape model |
| `sudo mt6885-apu vpu-mailbox-test` | Boot VPU0, exchange a versioned mailbox command and suspend |
| `sudo mt6885-apu vpu-loader-test` | Load the fixed private algorithm and compare 79 entry-code bytes |
| `sudo mt6885-apu vpu-boot-test` | Boot the fixed private VPU0 image and verify ready state, one interrupt and runtime suspend |
| `sudo mt6885-apu edma-copy-test` | Copy and verify 64 KiB through EDMA |
| `mt6885-apu-firmware FILE.img ...` | Inspect metadata and algorithm names in device-owned VPU partition dumps |
| `mt6885-apu-vector LIBMDLA_UT.so OUTPUT.vec` | Extract the private depthwise reference vector |
| `mt6885-apu-vector --maxpower LIBMDLA_UT.so OUTPUT.vec` | Extract the private convolution reference vector |

`mt6885-apu-info` is an alias for `mt6885-apu`. The `maxpower` command name
identifies a vendor test vector. It performs one bounded workload and does
not select an overclock or change voltage.

## Diagnostic kernel and private inputs

Hardware tests require the opt-in APU kernel profile. The ordinary release
profile leaves the APU nodes disabled. MDLA0, EDMA0 and VPU0 are enabled in
the tested profile. MDLA1, VPU1 and VPU2 remain disabled.

The vector extractor reads ELF symbols and load mappings without loading or
executing the stock library. Its output is created with mode 0600. Vectors,
firmware, stock binaries and decompilation are excluded from this package
and Git history. The firmware tool inspects and prepares files without executing their code.

For hardware self-tests, supply the extracted files through the Linux
firmware loader as `mediatek/mt6885/mdla-depthwise.vec` and
`mediatek/mt6885/mdla-maxpower.vec`. Initial tests use a RAM-only firmware
directory. Nothing is installed automatically. The kernel checks each
vector's exact length and SHA-256 before powering the engine.

The versioned native ioctl interface exposes metadata, revision, mapping,
fixed-workload diagnostics and I/O for two fixed models. It accepts no arbitrary command buffers,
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
orientation. Inspection alone establishes format validity. The fixed-model hardware
diagnostics below additionally test execution. Quantization and independent
model-output validation remain unfinished.

The parser, loader and diagnostic exporter have 29 unit tests. Including
model I/O and the other tools, the package has 79 unit tests. Proprietary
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
bounds or hardware execution. The separate fixed-model diagnostic below supplies a bounded hardware
backend. Independent model-output validation and general submission remain
unfinished.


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


## Complete fixed-model diagnostics

Export a private diagnostic image with
`mt6885-apu-model --prepare-test PRIVATE_MODEL.dla NEW_PRIVATE.diag`.
The destination must be new and is created with mode 0600. No hardware is
accessed during export. The file contains proprietary model payloads and
must stay outside packages and public history.

Provide the matching private images as
`mediatek/mt6885/mdla-awb.diag` and
`mediatek/mt6885/mdla-awb-landscape.diag` through the Linux firmware loader.
The kernel accepts only their exact lengths and SHA-256 values. The image
contains an offline arena, command relocations and layout metadata. This
is an internal diagnostic format, with no general submission ABI.

Diagnostic 249 executes both complete 73-command streams. Each test runs a
zero input, a synthetic three-channel byte pattern with a padding byte per
pixel, then the zero input again. Initial output contents differ between
repeated inputs. All 237,600 output bytes repeat exactly, with 233,421
portrait bytes and 233,433 landscape bytes changing for the second input.
Each pass takes about 73.5 ms at the bring-up clocks and produces one
completion interrupt. Five additional paired model cycles with concurrent
EDMA pass, and both engines and IOMMUs suspend afterward. Altered model
images and unprivileged reads through inherited descriptors are rejected.

These results establish complete fixed-model execution and repeatability.
They do not establish numerical accuracy, quantization semantics, sustained
performance or camera quality. The tests use synthetic input and capture
no camera frames. General-inference capability remains clear.


## Native model input and output

`mt6885-apu-run` executes either of the two digest-checked model images
through `/dev/apusys`. It requires root, the opt-in kernel and the matching
private firmware files. It uses glibc and opens no Android runtime.

```
sudo mt6885-apu-run portrait INPUT.raw NEW_OUTPUT.raw
sudo mt6885-apu-run landscape INPUT.raw NEW_OUTPUT.raw
sudo mt6885-apu-run --packed portrait PADDED_INPUT.raw NEW_OUTPUT.raw
```

Default input is exactly 256×256×3 bytes. The tool appends a zero padding
byte to each pixel. With `--packed`, supply all 262,144 input bytes directly.
The tool performs no image decoding, resizing, colour conversion, scaling
or quantization. Callers must prepare the tensor values themselves.

Output is a new mode-0600 file containing 237,600 raw bytes in the model's
output layout. Existing files are preserved. Portrait dimensions are
1×90×120×22, and landscape dimensions are 1×120×90×22. These tensors need
further interpretation and numerical validation before use in a camera
pipeline.

Diagnostic 250 passes both model orientations with zero and patterned
inputs. Returned file digests match the separate kernel diagnostics.
Three-channel and prepacked inputs produce identical results. A native C
test passes 31 layout, malformed-request, permission, concurrency and error
recovery checks, including an invalid output pointer after completion and
overlapping user input/output buffers. Original numerical workloads, EDMA
and runtime suspend still pass. Denial and Droidloom remain active.

The package installs no proprietary models and changes no firmware search
path. Current device testing keeps private files in RAM, so those files
must be supplied again after reboot. Fixed-model capability identifies this
bounded interface. General-inference capability remains clear.


## VPU boot-image preparation

`mt6885-apu-firmware --check-load PRIVATE_CAM_VPU1.img` prepares all three
Xtensa boot images offline. The metadata table describes 30 initialized
segments. The embedded ELF32 program tables additionally describe 12
zero-only segments across the three cores. Each core needs 898,144 bytes
of ELF zero-fill. Omitting those regions would leave required firmware
state uninitialized.

The native loader checks the Xtensa machine and executable entry, source
bounds, known memory banks, destination overlap and agreement between ELF
loads and partition metadata. It stages reset, main, local data and local
instruction banks independently per core. All twelve complete bank images
match an independent ELF loader byte-for-byte. New unit tests cover
truncation, unknown machines, invalid extents, overlap, unsupported banks,
metadata disagreement and ambiguous boot images.

This command accesses no device node and writes no firmware files. The
separate export and hardware test commands below exercise VPU0 startup.
The two algorithm-only partitions can still be inspected without
`--check-load`.


The loader also prepares a local-memory transfer bundle for each boot
executable. Each is 4 KiB and has two initialized records. BSS remains
zero-initialized in the offline bank images and is excluded from the boot
transfer. A metadata-based reference independently confirms all three boot
bundles. Diagnostic 255 verifies startup, mailbox commands and loading.

Preloaded algorithms have a separate observed descriptor format that can
include source marker 0xffffffff. Their record headers agree with nine
stock descriptors. The bootstrap receiver treats that marker as an address,
so sending it during SET_DEBUG faults. The boot exporter now forbids it.

## VPU0 firmware boot test

Prepare the private file offline with
`mt6885-apu-firmware --prepare-boot-test PRIVATE_CAM_VPU1.img NEW_PRIVATE.bin`.
The output must be new and is created with mode 0600. It concatenates the
1 MiB reset bank, 3 MiB main bank and 4 KiB local-memory bundle. The native
export matches the independent preparation byte-for-byte. It contains
proprietary firmware and must stay outside packages and public history.

Supply that file through the firmware loader as
`mediatek/mt6885/vpu0-boot.bin`. The kernel requires its exact size and
SHA-256 before powering VPU0. Run `sudo mt6885-apu vpu-boot-test` with the
opt-in kernel. The test starts the fixed firmware, waits up to two seconds
for ready, verifies its mailbox result and powers the core down before
removing its fixed-address mappings. It accepts no user commands.

Diagnostic 252 first reached ready in 7.6 ms with one interrupt. Ten mixed
cycles with simultaneous MDLA and EDMA passed in 8.0–10.9 ms per VPU boot.
All three engines and both IOMMUs returned to runtime suspend after each
cycle. Altered and truncated firmware is rejected before power-up, and an
inherited descriptor rejects an unprivileged read. Denial and Droidloom
remain active. VPU algorithm execution, dynamic firmware loading and
performance tuning remain unfinished.


## VPU mailbox and fixed algorithm loading

Diagnostic 255 also passes a native SET_DEBUG exchange with firmware
protocol value 0x21060112. The ready state includes the XOS context-unlock
flag. The kernel checks the command completion and one interrupt before
requesting power-down.

Prepare the private loader input with
`mt6885-apu-firmware --prepare-loader-test PRIVATE_CAM_VPU2.img NEW_PRIVATE.elf`.
The exporter selects only the VPU0 unpack algorithm, bounds its source and
program segments, checks the Xtensa executable entry and rejects other
partitions, cores, memory banks or ambiguous selections. The output is new
and mode 0600. Its complete bytes match the independent extraction.

Supply that private file as `mediatek/mt6885/vpu0-unpack.elf` through the
firmware loader. The kernel accepts only its exact length and SHA-256.
`sudo mt6885-apu vpu-loader-test` boots, performs the mailbox exchange, loads
the ELF through DO_LOADER and compares all 79 entry-function bytes at the
fixed algorithm address. It then suspends and frees the tested mappings.

Ten mixed mailbox/loader cycles with concurrent MDLA and EDMA pass. All
engines and IOMMUs suspend afterward. The original 31 native ABI checks and
inherited-descriptor checks pass too. These results establish loading and
entry-code integrity. No D2D image-processing request has been submitted.
Algorithm input/settings layouts and numerical output still need validation.

The root-only `fault_work` debugfs file makes the retained 72 KiB firmware
work area available after a failed test. Healthy tests return ENODATA there.
It was used to identify the bootstrap source-address exception. This is a
bring-up diagnostic with no stable userspace ABI.

## Phonewave diagnostic kernel requirement

APU diagnostics must retain the Phonewave configuration, including
`CONFIG_RUST=y` and `CONFIG_ANDROID_BINDER_IPC_RUST=y`.
The built-in Binder driver provides binderfs even with an empty legacy-device
list. A running `droidloomd.service` alone does not establish that Android booted.
After a diagnostic reboot, check `droidloomctl status` and wait for
Android boot completion with `droidloomctl wait`.

The board image packer checks the embedded configuration in the actual Image
when packaging a Phonewave tail. It rejects images lacking Binder before
writing an output file. Run its regression tests with
`python3 -m unittest discover -s docs-mt6889/reno5pro -p test_boot_checks.py`.
