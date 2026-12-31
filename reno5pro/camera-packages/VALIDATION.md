# Camera candidate validation

The local candidate is `2026.12.31.r1096-1` for aarch64. It contains
`braun`, `braun-cph2201` and `denial-app-camera`. Packages and the SHA256
manifest are in `/mnt/kernelstuff/project-mainline/out`. The packages have
not been installed on the phone.

## Source revisions

| Repository | Revision |
| --- | --- |
| Phonewave | `df98ed7` |
| Denial apps | `186faec` |
| GPUI | `cf41825` |
| Droidloom orientation branch | `c85f72d` |

Phonewave includes upstream `e00f05d` through merge `0a004f4`. The app
source includes upstream Camera features through merge `cb48cec`. GPUI
was fast-forwarded to provide the orientation-lock and transformed-text
APIs used by those features. Existing branches were backed up before
updates. No history was squashed.

## Checks passed

- Braun ARM64 release binaries built.
- Camera ARM64 release binary built at optimization level 3.
- Braun passed 88 library tests and one command-line test on the host.
- Five current Braun profile tests passed under ARM64 QEMU.
- Camera passed all 62 tests under ARM64 QEMU. They include pending-start
  cancellation and timeout, capture controls, overlays, rotation, MP4
  pause/resume and a 60 fps changing-frame recording test. Its ffprobe
  check confirmed 60/1 and decoded-frame checksums confirmed changing
  content. The encoder subprocess ran on the host.
- Droidloom camera core passed all 27 tests on the host and under ARM64
  QEMU. Rotation, selfie mirroring, RGBA, NV12, NV21, YUV420, YVU420,
  row padding, focus coordinates and JPEG metadata are covered.
- Four tuning-import tests passed, including neutral-grey preservation
  across the four committed colour profiles.
- Package metadata, aarch64 architecture, safe file paths, service
  selection and exact file contents were checked. Packaged executables
  match the tested release binaries.
- The exported Droidloom patch matches the committed source. It is kept
  beside this report so cleaning `.work` will not lose the changes.

Rust lint checks pass with allowances for existing current-compiler style
lints, `chunks_exact_to_as_chunks`, `new_without_default` in Braun and
`manual_is_multiple_of` in Camera. Cargo also reports that upstream GPUI
nightly-only manifest lint metadata is ignored by the installed compiler.

Regenerable Camera app build caches were cleaned after packaging. Source,
packages, checksums and test logs were retained.

## Still requiring the phone

- Install the three packages while Camera is closed, check the previous
  temporary service override and archive matching test colour overrides.
  Preserve any different manual calibration.
- Check daylight, indoor and dim-scene colour, grain, clipping and focus.
- Record and decode a rear-camera 60 fps MP4, check distinct frames and
  audio synchronization, then check longer recording stability. The known
  processed stream is 324 × 576, below HD resolution.
- Optimize and verify the selfie processing path before advertising its
  60 fps mode. Sensor capture already reached 59.99 fps.
- Build and install the Android camera provider with the orientation
  patch, then test portrait calls and still photos in the affected app.
  That app has not been identified. Native Linux video calls are unverified.

No kernel or boot-partition changes were made for this candidate.
