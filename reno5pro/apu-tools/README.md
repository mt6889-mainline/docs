# MT6885 APU native Linux bring-up tools

This package contains native Linux diagnostics for the MT6885 and MT6889
APU port. It has no Android, Bionic, Droidloom or Snap dependency.

**Model execution is not implemented yet.** A successful register read
validates one part of the power and clock path. It does not establish DMA,
interrupt handling, command submission or inference correctness.

## Tools

`mt6885-apu-firmware FILE.img ...` inspects device-owned `cam_vpu1`,
`cam_vpu2` and `cam_vpu3` partition dumps. It checks the MediaTek wrapper,
firmware metadata version, lengths, table limits and metadata ranges, then
lists VPU algorithm names. It never loads firmware or writes the device.
The parsed layout follows the supplied MT6885 vendor VPU source. Code and
algorithm payload semantics remain to be validated by the kernel loader.

`sudo mt6885-apu spec` queries the native `/dev/apusys` node. It reports
the APU generation, MDLA IP version, source-defined engine layout, command
size, exposed engines and driver capabilities. The report labels values
derived from the vendor source. A hardware revision appears only after a
successful register read. Reading the specification leaves the engine idle.
`mt6885-apu-info` remains an alias for compatibility.

`sudo mt6885-apu power-test` requests one revision read through the native
ioctl and verifies the engine returns to runtime suspend. This requires the
separate APU bring-up kernel profile. An unvalidated power transition can
fail or require a restart. Keep recovery access available for initial tests.

The node is root-only during bring-up. The versioned native Linux ioctl
interface accepts specification and power-test queries. It does not accept
the Android vendor APUSYS ioctl ABI. No model submission, arbitrary register
access or DMA mappings are exposed. `SPEC.md` documents the source evidence,
ABI and remaining work. The package installs the corresponding C header at
`/usr/include/mt6885-apu.h`.

## Package build

Run `makepkg` in this directory on Arch Linux ARM. For a host-side cross
build, use the same AArch64 glibc sysroot and Rust target used for the other
device packages. The recipe invokes `rustc` directly and needs no registry
dependencies. Keep `TMPDIR`, `BUILDDIR` and `PKGDEST` within the project.
`APU_BIN_DIR` can select prebuilt AArch64 glibc binaries for host packaging.
The recipe checks their machine type and dynamic linker before packaging.

Firmware and proprietary binaries are private inputs under
`.work/npu/blobs`. They are excluded from this package and Git history.

## Analysis helper

`ApuInterface.java` is a Ghidra script for selected ELF function offsets.
Its arguments are an output directory followed by offsets. Decompilation
is supporting evidence and must be checked against disassembly and the
matching vendor source. Generated decompilation stays in the private
workspace.
