# Reno5 Pro cameras on Denial Mobile

[Overview](README.md) · [Update the phone](phonewave.md) · [Hardware results](hardware.md)

All five modules can preview and take a JPEG, one at a time. The main,
selfie and 0.6× ultrawide views were confirmed upright in Camera. Tap to
focus works on the main camera. The other four modules have fixed focus.
Braun exposes the macro and monochrome modules as auxiliary cameras.
Separate app controls for those two are unconfirmed.

## Current camera work

The target is a clean, usable image with stable colour, focus and frame
delivery. Four colour modules now have AWB illuminant references and colour
matrices extracted from their local tuning libraries. The importer checks
record layouts, signed Q9 coefficients and neutral-grey preservation. No
vendor executable code is used. Per-unit lens shading is still absent.
The profiles have been accepted by the running service, but their appearance
still needs a visual check in daylight, indoor light and a dim scene.

Phonewave is updated through upstream `e00f05d`, with the existing local
history preserved. Camera app sources include the upstream Pro controls,
HDR, Fast, Night and DRO capture, manual exposure and white balance, focus
controls, RAW/DNG, overlays, MP4 recording, pause/resume and video snapshots.
These features need a device regression check with the newly built package.
The optional Hexagon NPU path is not supported on MT6885.

| Path | Measured result | Remaining check |
| --- | --- | --- |
| Main capture at 2304 × 1296 | 59.99 fps, no kernel sequence gaps | Long recording and thermal stability |
| Main processed portrait preview at 324 × 576 | 59.99 fps, 16.7 ms median interval | Saved MP4 frame cadence and appearance |
| Selfie capture at 3280 × 2464 | 59.99 fps with coherent capture buffers | Processing fast enough for 60 fps delivery |
| Selfie full-quality preview at 616 × 820 | About 30 fps with the sensor at 60 fps | GPU processing optimization |
| Ultrawide, macro and monochrome | Existing approximately 30 fps paths | No 60 fps mode advertised |

The main 60 fps mode is a reduced sensor mode. Its current processed
preview is below HD resolution. The Camera app records processed preview
frames, so the sensor size does not imply a 2304 × 1296 recording. Colour
processing and noise reduction remain enabled in the final local build.
An experimental faster selfie preview was not accepted as a verified mode.

The app now queries device video modes, changes sensor timing before
recording and waits for the new stream before starting its encoder. It
restores the normal photo stream on stop, cancel, hide or camera switch.
Unsupported frame rates produce an error. The device profile currently
advertises only the verified main-camera 60 fps mode.

Portrait video-call work is on Droidloom branch
`fix/portrait-camera-streams`. The patch keeps Android buffer dimensions,
mount orientation, focus coordinates and JPEG orientation consistent. All
27 camera-core tests pass, including rotated RGBA and four YUV layouts,
selfie mirroring and buffer padding. The Android provider binary and an
actual portrait video call still need testing. The affected app has not
been identified yet. Native Linux video-call behaviour is unverified.

No kernel flash was needed for these sensor-rate tests. The existing
drivers already expose the needed modes and blanking controls. Live tests
stopped when the owner took the phone. The new app, packaged service and
orientation patch have not been installed. The previous temporary service
override is under `/run` and disappears on reboot. The four `/etc/braun`
colour overrides persist, with previous files backed up under
`/var/lib/phonewave-camera/backup/`.

### Local build and packages

The [package recipe](reno5pro/camera-packages/PKGBUILD) builds three
aarch64 packages, `braun`, `braun-cph2201` and `denial-app-camera`. The device
package keeps the boot tail GPU environment and selects the packaged
`/usr/bin/braun`. Otherwise an older board service override would keep
running the boot tail binary after a pacman upgrade. Package-owned profiles
go under `/usr/share/braun/calibration`. Manual `/etc/braun` overrides take
priority, followed by packaged profiles and the boot tail. The test copies
in `/etc/braun` need checking during installation so they do not hide future
package updates. No boot partition or user media is modified.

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

Close Camera first. Use the tools paired with the running kernel. The
December root filesystem has an older copy of braunctl.

    ctl=/usr/lib/modules/$(uname -r)/libexec/braunctl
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
