# MT6885 and MT6889 APU bring-up

## Current status

| Component | Status | Evidence |
| --- | --- | --- |
| Native Arch tools | Working for diagnostics | AArch64 glibc tools and pacman package |
| Native device node | Working for diagnostics and fixed-model I/O | Root-only `/dev/apusys`, versioned ABI |
| Specification report | Working | Source layout and hardware revision reported separately |
| MDLA0 power and clocks | Working in test profile | Repeated power cycles, revision 0x00000100 |
| Paired APU IOMMUs | Working in fixed tests | Both EMI paths initialized with shared translations |
| EDMA0 | Working in fixed tests | Exact 65,536-byte device-driven copy |
| MDLA0 depthwise workload | Working in fixed tests | All 31,744 output bytes match |
| MDLA0 convolution workload | Working in fixed tests | All 2,097,152 output bytes match |
| 73-command MDLA chain | Working in fixed tests | All 2,317,312 bytes match, ten concurrent EDMA cycles pass |
| Native model preparation | Working offline for two models | Complete buffer images match an independent reference |
| Runtime power-off | Working in tested cycles | MDLA0, EDMA0, VPU0 and both IOMMUs return to suspend |
| Compiled-model inspection | Working for one format | Two device-owned camera models parse completely |
| Two complete fixed models | Working for execution and repeatability | Both 73-command streams complete with input-dependent output, numerical accuracy unverified |
| General model execution | Not implemented | Compiler/runtime and model-submission interface remain |
| MDLA1 | Untested | Disabled in the test profile |
| VPU0 firmware boot | Working in fixed tests | Ready interrupt and power-down pass, including ten concurrent MDLA/EDMA cycles |
| VPU mailbox and fixed loader | Working in fixed tests | Version exchange and entry-code comparison pass |
| VPU image processing | Not implemented | D2D request and output validation remain |
| VPU1 and VPU2 | Untested | Images prepare offline, cores disabled |
| Camera acceleration | Not implemented | Requires an inference or processing pipeline |
| Performance and efficiency | Unverified | Bring-up clocks, no sustained benchmark yet |

## Recent progress

Diagnostic 245 resolved the numerical corruption. The APU uses south and
north IOMMUs for interleaved memory traffic. Leaving one uninitialized
caused untouched output blocks despite successful completion interrupts.
An independent EDMA copy reproduced the fault and confirmed the correction.

Cleaned diagnostic 246 passed both MDLA workloads and EDMA, followed by 20
sequential cycles of all three tests and five simultaneous MDLA/EDMA cycles.
Every compared byte matched. Both engines and both IOMMUs returned to
runtime suspend. Power and mapping diagnostics also passed afterward. Final diagnostic 247
passed another five mixed cycles using the installed
`mt6885-apu-tools 0.3.1-1` package. Its AVB signature and payload hash
verified before the boot-only flash.

These results establish fixed-workload execution. They do not establish
general model execution, sustained stability, throughput or camera support.
No personal camera frames or application data were used in these checks.

## Layout and use

- Kernel source is in `linux-7.4`, branch `mainline/mt6889`.
- Opt-in configuration is `arch/arm64/configs/reno5pro-apu.config`.
- Opt-in device tree is `mediatek/mt6885-oppo-reno5pro-apu.dtb`.
- Native source, ABI, packaging and reference are in `reno5pro/apu-tools`.
- Private inputs, logs and build caches remain under `.work/npu` in the
  project workspace. Proprietary files are excluded from commits and packages.

`mt6885-apu spec` queries metadata. Active diagnostics are `power-test`,
`dma-test`, `selftest`, `selftest-maxpower`, `chain-test` and
`edma-copy-test`, requiring
root and the APU test profile. Fixed-workload tests also require privately
extracted firmware vectors. See `apu-tools/README.md` for details.

Boot updates use LK fastboot and touch only the boot partition. Existing
Denial userspace and user data remain intact. Ordinary release kernels keep
the APU path disabled. No Snap or Android runtime is required.

## Validation and limits

Host validation covers arm64 W=1 components, the full Image and DTB,
strict checkpatch, binding schemas, matching C/Rust ioctl layouts and
79 tool unit tests. Device checks cover numerical comparisons, concurrent
transfers, mapping checks, runtime PM and native ABI error handling.

The fixed-workload drivers bound completion waits and retain DMA backing
and power if completion becomes uncertain. Recovery currently requires a
reboot in that case. Manual bind and unbind controls are suppressed.

Next work is a native model/runtime interface and independently validated
command generation. VPU algorithms and higher clock operation remain separate
bring-up tasks. The implementation reference is `apu-tools/SPEC.md`.

The native model inspector additionally parses two device-owned camera
models without invoking Android code. Both contain a 73-record command
payload and complete buffer, tensor and relocation inventories. Version
0.5.0 of the tools also prepares complete model buffers and address relocations
offline. Both staged models match an independent reference at two simulated
allocation bases. A bounded fixed-model backend now runs these two images. General model
submission and independent numerical validation remain unfinished.


Diagnostic 248 adds a fixed 73-command chain and verifies each separate
output against the known reference. It passes ten simultaneous chain/EDMA
cycles and all original diagnostics. All 51 tool unit tests pass natively
on the phone. The native Arch package is `mt6885-apu-tools 0.5.1-1`.
General model submission, model compilation and VPU startup remain open.


Diagnostic 249 executes both complete models with synthetic inputs in about
73.5 ms per pass. Identical inputs yield identical 237,600-byte outputs,
while the changed input changes over 233,000 output bytes. Five paired model
cycles with concurrent EDMA also pass. Both engines and IOMMUs suspend after
testing. Altered model files and unprivileged inherited debugfs descriptors
are rejected. Numerical accuracy and camera acceleration remain unverified.
The native Arch tools are version 0.11.0.


Diagnostic 250 adds bounded native model I/O through `/dev/apusys`.
`mt6885-apu-run` accepts raw tensor input and creates a raw output file for
either verified image. Both orientations match the earlier hardware output
digests. Thirty-one native ABI and error-handling checks pass, including
concurrent callers, overlapping user buffers and recovery after an output
copy fault. Private test models currently live in RAM and need supplying
after reboot. General model execution and numerical accuracy remain open.


Native VPU preparation now reconstructs all three Xtensa boot images,
including the zero-initialized regions absent from the partition code table.
All twelve reset/main/local-data/local-instruction images match an
independent ELF loader byte-for-byte. VPU0 hardware startup now passes too.


Local-memory transfer descriptors are prepared too. All three 4 KiB boot
bundles match an independent implementation, and nine existing algorithm
headers confirm file-backed and zero-fill record encoding. This preparation
used no physical-memory dump. Diagnostic 252 subsequently booted VPU0.

## Current VPU validation

Diagnostic 252 reaches VPU0 firmware-ready in 7.6 ms on the first test and
8.0–10.9 ms across ten additional boots with simultaneous MDLA and EDMA.
Each reports one interrupt. All engines and IOMMUs suspend after each
cycle. Altered and truncated firmware and unprivileged inherited descriptors
are rejected. The 31 native MDLA ABI checks still pass. Denial and Droidloom
are active, with existing userspace unchanged.

The native package adds `mt6885-apu vpu-boot-test` and an offline VPU0 image
export command. Private firmware stays in RAM and is excluded from packages
and Git. VPU0 boot is working for diagnostics. VPU algorithms, general model
compilation, complete-model numerical accuracy and camera acceleration remain
unfinished.


## Current mailbox and loader validation

Diagnostic 255 fixes the bootstrap local-transfer format. The firmware
receiver requires initialized sources and faults on a zero-fill marker.
Corrected boot bundles contain two records and still match an independent
metadata-based reference. All twelve complete ELF bank images retain their
verified BSS initialization.

VPU0 now exchanges mailbox commands and loads one fixed device-owned
image-processing ELF. The driver compares its complete 79-byte entry
function at the expected address. Ten concurrent loader, MDLA and EDMA
cycles pass, with all engines and IOMMUs suspended afterward. The tools
package is 0.11.0. VPU image processing and general inference remain open.
