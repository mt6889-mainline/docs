# Reno5 Pro cameras on Denial Mobile

[Overview](README.md) · [Update the phone](phonewave.md) · [Hardware results](hardware.md)

All five modules can preview and take a JPEG, one at a time. The main,
selfie and 0.6× ultrawide views were confirmed upright in Camera. Tap to
focus works on the main camera. The other four modules have fixed focus.
Braun exposes the macro and monochrome modules as auxiliary cameras.
Separate app controls for those two are unconfirmed.

## Current camera work

The installed Arch Linux ARM packages are `2027.01.01.r1107-1` for
`braun`, `braun-cph2201` and `denial-app-camera`. Diagnostic boot 223 adds
the matching full-resolution sensor format. Use that kernel with this
package set or newer counterparts so both agree on the mode format.
The packaged service runs
`/usr/bin/braun`, with no temporary executable override.

The CPU performs exact preview binning for normal main, selfie and
ultrawide modes. Vulkan handles their colour processing and denoising.
The full-resolution preview and still ISP use Vulkan. This division made
Camera use noticeably smoother for the owner. Colour matrices and AWB
references for four modules come from local tuning data. Per-unit lens
shading and further visual quality checks remain open.

| Path | Measured result | Remaining check |
| --- | --- | --- |
| Main normal preview | 578 × 770 at about 30 fps | Longer use and visual quality |
| Main reduced-mode preview | 324 × 576 at about 60 fps | Longer recording and audio synchronization |
| Main 64 MP preview | Full 9248 × 6936 sensor readout, 693 × 924 processed view at about 10 fps | Visual colour confirmation and sustained use |
| Main 64 MP JPEG | Nonblank 6936 × 9248 image, about 19 seconds after shutter | Visual detail, colour and noise |
| Selfie full-quality preview | 616 × 820 at about 30 fps | Processed 60 fps delivery |
| Ultrawide, macro and monochrome | About 30 fps | No 60 fps mode advertised |

### 64 MP mode

Camera offers a **64 MP mode** setting and displays the active mode and
expected JPEG dimensions. The OV64B uses the vendor full-resolution
on-sensor remosaic sequence. The 64,144,128 output pixels come from real
9248 × 6936 sensor readout. Normal mode bins to 4624 × 3468. The sensor
full mode runs at about 15 fps, with processed preview around 10 fps.
The owner chose to retain this full-mode preview.

Changing both readout flips corrected the full-mode orientation but also
changed its Bayer phase. Reporting BGGR for that RGGB stream swapped red
and blue, as the owner observed. Boot 223 reports RGGB for full readout
and BGGR for both binned modes. Braun now carries the negotiated phase
through the receiver, preview statistics, demosaic and saved image.
No colour-matrix or saturation adjustment was used for that correction.
The owner confirmed correct colours and upright 64 MP preview after installation.

A full still takes about 19 seconds to process and save. While that still
is developing, its preview is temporarily limited to 4 fps. Normal idle
64 MP preview remains about 10 fps. Large compute passes are split into
bounded submissions to stay within the GPU watchdog limit. Earlier
unsplit passes could return a completed but blank JPEG after a cancelled
GPU job. The corrected capture produced a nonblank full-size JPEG with
no GPU timeout. Peak service memory during full capture was about 1.8 GiB.
The capture allocation budget allows two full-size buffers, with a
one-buffer fallback on allocation failure. The board CMA allowance is
384 MiB. These allocation changes did not increase the measured preview
rate.

An initial post-boot full-mode stream stopped with a sensor-frame timeout.
The next stream, a full capture, two more full/normal mode-switch cycles
and an empty shader-cache run passed. The timeout has not been reproduced.
Longer startup observation remains open.

### Other features and limits

Phonewave includes upstream camera changes through `e00f05d`. Camera has
Pro controls, HDR, Fast, Night and DRO capture, manual exposure and white
balance, focus controls, RAW/DNG, overlays, MP4 recording, pause/resume and
video snapshots. Both stills and previews retain colour processing and
noise reduction. The optional Hexagon NPU path is unsupported on MT6885.

The main 60 fps path currently records processed 324 × 576 preview frames.
A 2304 × 1296 sensor mode does not imply an HD recording. The app changes
sensor timing before recording and waits for a new preview frame before
starting the encoder. Unsupported rates return an error. Only the verified
main-camera 60 fps mode is advertised by the device profile.

Portrait video-call work remains on Droidloom branch
`fix/portrait-camera-streams`. Its 27 camera-core tests pass, covering
rotation, selfie mirroring, RGBA, four YUV layouts, row padding, focus
coordinates and JPEG metadata. The Android provider has not been rebuilt
and installed with that patch. Portrait calls remain unverified.

### Local build and packages

The [package recipe](reno5pro/camera-packages/PKGBUILD) builds three
aarch64 packages, `braun`, `braun-cph2201` and `denial-app-camera`. The device
package keeps the boot tail GPU environment and selects the packaged
`/usr/bin/braun`. Otherwise an older board service override would keep
running the boot tail binary after a pacman upgrade. Package-owned profiles
go under `/usr/share/braun/calibration`. Manual `/etc/braun` overrides take
priority, followed by packaged profiles and the boot tail. Matching earlier test colour overrides were archived during installation.
Different manual calibration is preserved. Package installation does not
modify user media. The full-resolution sensor changes required a separate
boot-only fastboot flash.

For a native Arch Linux ARM build, place the source repositories beside
this docs repository and run `makepkg` in `reno5pro/camera-packages`.
Cross-builds can supply `BRAUN_BIN_DIR` and `CAMERA_BIN_DIR` pointing to
their aarch64 release binaries. The recipe checks the ELF architecture.
Build and staging directories should be under the project workspace.
The [candidate validation report](reno5pro/camera-packages/VALIDATION.md)
records the source versions, passed checks and remaining phone tests.

The [colour importer](reno5pro/import-camera-colour.py) only reads local
libraries. Run `python3 reno5pro/test-camera-colour.py` from this repository
to check its synthetic record layouts and rejection paths. Full tuning
libraries are excluded from the repository and packages.

## Baseline results on boot 122

| Camera | Braun ID | CSI port | Preview | Preview fps | JPEG width × height |
| --- | --- | --- | --- | ---: | --- |
| Main rear | `ov64b` | 3 | 578 × 770 | 30.00 | 3468 × 4624 |
| Selfie | `imx615` | 0 | 616 × 820 | 30.01 | 2464 × 3280 |
| Ultrawide | `imx319` | 2 | 612 × 816 | 29.99 | 2448 × 3264 |
| Macro | `ov02b10` | 1A | 600 × 800 | 30.15 | 1200 × 1600 |
| Monochrome | `gc02m1b` | 1B | 600 × 800 | 30.03 | 1200 × 1600 |

Each rate covers 300 preview intervals after 60 frames of warm-up. Braun
used Mali-G77 Vulkan compute on every sensor. These measurements cover
frame delivery to a client. Panel refresh, video recording and 60 fps
capture need separate tests. The JPEG check read the dimensions and
start and end markers in memory on the phone, then discarded the data.
The JPEG dimensions reflect the active sensor mode after rotation.

Both test sequences returned to the main camera after using the other
four. The five sensors, SENINF and CAMSV entered runtime suspend after
capture. The release image used the same compressed kernel, Braun
binaries, service configuration and ten camera profile files as boot 122.
The release ramdisk omits the diagnostic key.

## Use the phone terminal

Close Camera first. Use the installed package tools paired with the
current service.

    ctl=/usr/bin/braunctl
    "$ctl" cameras
    "$ctl" list
    "$ctl" fps imx615

Replace the sensor ID to test another module. The fps command opens a
live stream, measures frame arrival and releases each buffer without
saving pictures. A second camera client can interrupt a running test.

To take a macro or monochrome photo, use a new file name for each shot.
These commands save images in your home directory.

    "$ctl" shot ov02b10 "$HOME/macro-$(date +%s).jpg"
    "$ctl" shot gc02m1b "$HOME/mono-$(date +%s).jpg"

## Routing and calibration

The board file is `arch/arm64/boot/dts/mediatek/mt6885-oppo-reno5pro-camera.dtsi`.
Each receiver has a switchable link to CAMSV0. CSI1 has two one-lane
D-PHY inputs in one register block. The second PHY cell selects half A
or B. The monochrome sensor sends Y10 samples, which CAMSV expands to
Y14. Braun bypasses colour reconstruction for that module.

The device tree reports counter-clockwise corrections of 90° for the
IMX615 and 270° for the IMX319. Braun converts to clockwise coordinates
and mirrors the selfie preview. The main sensor retains its 90° correction.

In the boot tail, `braun-sensors/` supplies the gain curves and black and
white levels. The `braun/` profiles select roles and optional filtering.
A file in `/etc/braun/` overrides a device profile. The message
`calibration has no colour: untuned` means Braun lacks measured colour
calibration for that module. The monochrome module does not need a colour
matrix. Four new colour profiles address the previous missing AWB and CCM
data. Main-camera focus and sensor correction data from the EEPROM serve
separate purposes. Visual colour accuracy, grain and fringing still need
checking, especially in low light.
