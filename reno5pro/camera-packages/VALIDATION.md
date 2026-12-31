# Camera package validation

The installed package set is **2027.01.01.r1107-1** for aarch64, containing
`braun`, `braun-cph2201` and `denial-app-camera`. Installation used
`pacman -U` on the phone. Diagnostic boot 223 was flashed through LK with
`fastboot flash boot`. Recovery and userdata were left unchanged.

## Source revisions

| Repository | Revision |
| --- | --- |
| Linux | `ebd76215d` |
| Phonewave | `ae11cf3` |
| Denial apps | `57334fc` |
| GPUI | `cf41825` |
| Droidloom orientation branch | `c85f72d` |

Phonewave includes upstream `e00f05d` through merge `0a004f4`. Camera
includes the upstream features through merge `cb48cec`. Existing local
history was preserved. The full-resolution kernel, service and app changes
are separate commits on `camera/mt6889-64mp`.

## Build and automated checks

- Braun and Camera release binaries built for aarch64.
- Braun passed 102 library tests on the actual phone with mandatory GPU
  tests enabled. One test is intentionally ignored. Two tests needing source
  fixture paths passed separately under ARM64 QEMU on the host.
- Camera passed all 73 tests on the actual phone. They include capture
  readiness, mode geometry, rotation, recording cancellation, audio fallback
  and a 60 fps changing-frame MP4 test.
- The new format regression accepts RGGB and BGGR negotiation and rejects
  unsupported formats and unexpected dimensions.
- Hardware GPU tests cover full still pipelines, all four large-image
  rotations, banded-dispatch CPU/GPU parity and normal CPU preview binning.
- Seven OV64B source checks pass with
  `python3 docs-mt6889/reno5pro/test-ov64b-modes.py` from the project root.
  They check geometry, line timing, link frequency, receiver bounds, vendor
  table equivalence, orientation bits and the full-mode Bayer code.
- Kernel build and strict checkpatch pass without warnings for the patch.
- Braun Clippy passes with the existing current-compiler allowances for
  `chunks_exact_to_as_chunks` and `new_without_default`. Camera uses the
  existing `manual_is_multiple_of` and `chunks_exact_to_as_chunks` allowances.
  Cargo reports the pre-existing unsupported GPUI nightly manifest metadata.
- Package architecture, metadata, archive paths and exact binary contents
  were checked before installation. Installed executable hashes match the
  packaged release binaries.

## Device measurements

| Check | Result |
| --- | --- |
| Kernel and receiver full-mode format | RGGB10, 9248 × 6936 |
| Full-mode preview | Three repeated runs at 10.00 fps over 300 intervals each |
| Empty shader-cache full preview | 11.34 fps over 300 intervals |
| Normal main preview | About 30 fps after full-mode closure |
| Reduced main preview | 60.02 fps, 16.6 ms median, 18.1 ms p95 |
| Full JPEG | 6936 × 9248, nonblank, about 19.1 seconds after shutter |
| JPEG brightness check | Y min 15, average 112.186, max 247 after scaling |
| GPU faults and timeouts | None during boot 223 validation |
| Owner visual check | Correct blue/red colours and upright 64 MP preview |

Before the colour correction, the previous build also rechecked selfie
and ultrawide previews at 30.00 fps, macro at 30.16 fps and monochrome at
30.04 fps. Sensor-mode and processing geometry remain unchanged for those
modules in this correction.

The first full-mode test after boot ended with a sensor-frame timeout.
The retry, full JPEG, two repeated full/normal cycles and the empty
shader-cache test passed. The first failure has not been reproduced and
remains an observation item. It was not a GPU watchdog event.

Temporary camera images stayed in RAM. Validation inspected dimensions
and brightness only and removed the test JPEG. No user photos were viewed
or copied. Raw statistics used during Bayer diagnosis were reduced in
memory without saving frames.

## Installed service and rollback

The package drop-in selects `/usr/bin/braun` and enables CPU preview
binning for normal supported modes. The existing boot-tail Mesa environment
is preserved. The full-mode service and cache test overrides were removed.
Calibration backups are under
`/var/lib/phonewave-camera/backup/install-r1107` and earlier install folders.
Manual calibration differing from the old test profiles was preserved.

Packages and `camera-2027.01.01.r1107-1.sha256` remain in
`/mnt/kernelstuff/project-mainline/out`. Diagnostic 222 remains available
as a boot rollback, with the earlier 64 MP colour issue. Pair older kernels
with their tested package versions when checking a regression.

The boot image SHA256 and AVB signature were verified. Its LK header,
ramdisk and DT table match diagnostic 222. The decompressed kernel matches
the new Image and contains exactly one board DTB. Only boot was flashed.
Denial, Droidloom and NetworkManager were active after validation.

## Remaining limits

- 64 MP preview is about 10 fps by the owner's choice. Still processing
  takes about 19 seconds and temporarily lowers preview delivery to 4 fps.
- Full capture used about 1.8 GiB peak service memory in the prior build.
- Per-unit lens shading, low-light quality, noise and fringing need further
  visual evaluation. Correct channel order does not establish colour accuracy.
- Main 60 fps delivery is below HD at 324 × 576. Longer real recordings,
  audio synchronization and sustained thermal behaviour remain unverified.
- Selfie sensor capture reaches 60 fps, with processed preview around 30 fps.
- The Android provider with the portrait-call patch has not been built or
  installed. Its earlier 27 core tests passed, but portrait calls are unverified.
- The optional Hexagon NPU path is unavailable on MT6885. Classical ISP
  denoising remains enabled.
