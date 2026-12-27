# Reno5 Pro cameras on Denial Mobile

[Overview](README.md) · [Update the phone](phonewave.md) · [Hardware results](hardware.md)

All five modules can preview and take a JPEG, one at a time. The main,
selfie and 0.6× ultrawide views were confirmed upright in Camera. Tap to
focus works on the main camera. The other four modules have fixed focus.
Braun exposes the macro and monochrome modules as auxiliary cameras.
Separate app controls for those two are unconfirmed.

## Results on boot 122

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
calibration for that module. Main-camera focus and sensor correction
data from the EEPROM serve separate purposes. Colour accuracy, grain and
fringing remain open, especially in low light.
