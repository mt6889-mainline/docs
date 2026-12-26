# Hardware results on CPH2201

[Overview](README.md) · [Reproduce the checks](validation.md) · [Driver map](architecture.md)

The table records what ran on this handset using Linux 7.4 and a RAM-only
Arch Linux ARM shell. Boot 61 passed 93 checks, including the optional
sleep and audio checks. Boot 62 kept the console visible during the video
power tests and passed 90 checks. Both runs skipped three manual input
checks. Boot 62 also skipped the two sleep checks by design. Neither run
had a failed check. Both ended with a verified restore of the original
Android boot partition. These are short hardware tests. A full Arch
installation and a graphical session remain untested.

Boot 86 passed 108 checks on the combined sensor and radio image. It
skipped the three manual input checks. After 4005 ms in suspend-to-idle,
the RTC woke the phone. All three passive scans received beacons on both
bands. The Bluetooth controller answered during the second scan. The
complete log includes the return to LK. The restored Android boot
partition matched the backup.

Boot 68 supplied useful individual measurements, but its saved log lacks
the initial boot marker and contains radio errors. Treat its observations
as component evidence only. Boots 85 and 86 provide later radio results.

## Component results

| Component | Status | Evidence and limits |
| --- | --- | --- |
| Boot, memory and chip ID | Works | LK starts Linux. All eight CPUs come online. Linux sees 12 GiB of RAM and detects the MT6885 family. Bash, uname and dmesg run from the initramfs. |
| CPU and power | Partial | Both clusters enter PSCI power-down and switch between three divider settings. Little cluster runs at 895, 1343 and 1791 MHz with 800, 812.5 and 931.25 mV. Big cluster runs at 365, 547 and 730 MHz at 650 mV. Values are rounded. |
| Suspend | Partial | Device suspend and an RTC wake from suspend-to-idle after 4091 ms on IRQ 236 passed on boot 61. Deep sleep is unverified on this branch. |
| Display | Partial | Downstream DRM v2 drives the 1080 × 2400 console and Linux logos. The ANA6705 panel measured about 60 Hz across resume. Brightness read back as 400 and 640 on boot 61. Boot 62 had no visible blanking. Boot 68 maintained 60 Hz and brightness 1023 across the video power tests. No 90 Hz result yet. |
| Touch and volume keys | Works | Samsung S6SY792 touch and both volume keys delivered events on boot 28. The separate PMIC power key registers and still needs a press test. |
| GPU | Partial | Panfrost G77 completed WRITE_VALUE jobs across runtime suspend. The clock and voltage changed between 350 MHz at 625 mV and 836 MHz at 750 mV. Mesa rendering remains untested. |
| MDP and video power | Works in timed tests | MDP shuts off at idle and wakes on demand. Both decoder and both encoder clock controllers and all four video SMI larbs passed three runtime PM cycles each on boots 61, 62 and 68. The MDP protection timeouts did not recur. |
| Clocks and interconnect | Partial | MM and MDP gates, display CMDQ, SMI, DVFSRC and EMI interconnect drivers bind. Dynamic CCI and DRAM scaling remain incomplete. |
| Hardware JPEG | Works in timed tests | On boot 77 the V4L2 encoder and decoder completed two 128 × 128 round trips with opposite luma patterns. |
| H.264 video | Failing | On boot 77 the VCU passed DMA checks and reported H.264 in both format tables. Both session opens failed with -EIO before a frame could be submitted. |
| UFS | Partial | Three logical units enumerated, including the 256 GB user unit. No filesystem mount or write test. |
| USB | Partial | ACM and a read-only 64 MiB FAT RAM disk enumerate. The host read UNAME.TXT. Host mode and writable transfers remain unverified. |
| Pinctrl, GPIO and I²C | Partial | Active board devices include the touchscreen, volume keys and battery gauge. Other pins and buses are untested. |
| Battery and thermals | Partial | Gauge current, voltage, temperature, MP2650 status and limits, LVTS readings and cooling maps are present. Sustained load and charge control need validation. |
| Audio | Partial | MT6885 and MT6359 register playback and capture. The 48 kHz capture pointer advanced 3104 frames on boot 68 and VAUD18 switched on and off. Microphone signal, headset routing and speaker output remain unverified. |
| Torch and notification light | Unverified | Two MT6360 flash channels registered at brightness zero. Neither has a confirmed light output. A physical notification LED is unconfirmed. |
| Vibration | Failing | The AW8697 ID read timed out. I²C9 is disabled until the actuator responds. |
| Wi-Fi | Partial | Gen4m brings up wlan0 without a firmware reset. Boot 85 completed 38 channels per scan. Boot 86 received beacons in both bands on all three scans. Association, DHCP and data transfer remain untested. |
| Radio power management | Partial | On boots 85 and 86, the test changed and restored the nl80211 power-save setting on each interface cycle. No AHB RX sleep protection errors appeared. Connected suspend and actual power draw remain untested. |
| Bluetooth | Partial | On boot 86 hci0 returned its version, verified its factory address and reported LE features after an idle interval during a Wi-Fi scan. Pairing, data transfer and Bluetooth audio remain untested. |
| Accelerometer and gyroscope | Works on demand | The LK-staged SCP runs NanoHub. The BMI160 returned changing three-axis readings through IIO. The driver sent factory calibration for acceleration, gyro and light. Continuous streaming remains untested. |
| Compass | Partial | The AKM09918 supplies changing magnetic field samples. The field magnitude needs investigation before using these readings for heading. |
| Ambient light | Partial | The TCS3701 returned raw IIO readings of 712 and 1032 on boot 68. Lux conversion and automatic brightness are unverified. See the [NanoHub guide](Documentation/iio/mt6885-nanohub.rst) for units and calibration. |
| Proximity, barometer and GPS | Pending | No Linux proximity reading or GNSS fix yet. Android's sensor list did not expose a barometer. |
| UART and SPI | Untested | No external loopback or peripheral transfer test. |
| Camera, modem and fingerprint | Deferred | No functional test on this kernel. |

## Interpreting power results

On boot 60, bit 19 in both SPM power status registers cleared after
unused clock cleanup and returned when the codec tests started. MDP no
longer needs a permanent power vote. Actual battery savings remain
unmeasured. See [power and performance references](references.md#power-and-performance).

LK places the kernel at 0x40080000, which produces a nonfatal alignment
warning. Deep sleep, voltage scaling across the full CPU and GPU ranges,
CCI and DRAM scaling, and charger control remain incomplete. The gauge
and USB voltage readings alone cannot establish charging. Use short,
attended tests until the thermal and charging paths have been validated.

## Boot and display measurements

The OPPO 4.19 tree and MT6891 7.3.3 at `db705ec9e` were used as
references. The CPH2201 handoff check matched all 30 fixed reservations,
DRAM ranges and initrd bounds. Linux saw 12 GiB of RAM and brought all
eight CPUs online. Boot 31 ran Arch Linux ARM Bash, uname and dmesg and
returned to LK after 340 confirmed display transfers. The original Android boot
partition was restored and verified against the saved SHA-256 digest.

On the Samsung ANA6705, LK reports the start of the reserved framebuffer
at `0x77110000` and leaves two 540-pixel overlays reading the third page
at `0x784fc000` and `0x784fc870`. Each row occupies 4352 bytes. The screen
holds its previous frame until a DSI memory write. The default atomic DRM
driver uses display mutex 0 at `0x14117000` to send console damage. It
preserves LK clock rates and compression, holds the panel supply and
checks the scanout after suspend. The display GCE observes DSI0 frame
completion. This path has one fixed mode. See [the display port notes](display-port.md)
for the separate v2 pipeline and refresh switching work.

The fourth boot visibly replaced the OPPO splash. Framebuffer readback
matched eight 80 by 80 Tux logos and showed text beneath them. The check
starts at 2166136261, XORs each opaque ARGB pixel into the accumulator,
then multiplies by 16777619 modulo 2^32. The expected value for each copy
of `drivers/video/logo/logo_linux_clut224.ppm` is `0x642ef53e`. The font is
Terminus 16 by 32. The VT displays kernel messages and the initramfs check
result. Bash input is on USB serial.
