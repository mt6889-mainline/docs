# Hardware results on CPH2201

[Overview](README.md) · [Reproduce the checks](validation.md) · [Driver map](architecture.md)

The table combines timed Linux 7.4 tests and the [installed Arch Linux ARM session](phonewave.md). Boot 61 passed 93 checks, including the optional
sleep and audio checks. Boot 62 kept the console visible during the video
power tests and passed 90 checks. Both runs skipped three manual input
checks. Boot 62 also skipped the two sleep checks by design. Neither run
had a failed check. Both ended with a verified restore of the original
Android boot partition. These are short hardware tests. The installed system was tested separately.

Boot 86 passed 108 checks on the combined sensor and radio image. It
skipped the three manual input checks. After 4005 ms in suspend-to-idle,
the RTC woke the phone. All three passive scans received beacons on both
bands. The Bluetooth controller answered during the second scan. The
complete log includes the return to LK. The restored Android boot
partition matched the backup.

[Boots 88 through 90](validation.md#verify-cpu-and-cci-scaling) covered all
16 operating points on each CPU cluster and the CCI. Boot 88 passed 100
checks with continuous display. Boot 89 passed 105 after an RTC wake at
4124 ms. Boot 90 repeated the CPU sweep and pinned workload with the
screen on. It passed 100 checks and skipped two sleep checks and three
manual input checks. All three boots returned to LK with no failed
checks. The restored Android boot partition matched its backup each time.

Boot 68 supplied useful individual measurements, but its saved log lacks
the initial boot marker and contains radio errors. Treat its observations
as component evidence only. Boots 85 and 86 provide later radio results.

Boot 91 exercised the five DRAM rates. Boot 92 verified CPU-driven EMI
votes but lost the compass and light sensor when AP I²C1 claimed the SCP
pins. The AW8697 also timed out. Boot 93 preserved the SCP pins, applied
the board pull-ups and initialized the shared controller timing. Both
sensors returned two samples and the AW8697 verified its waveform. The
[combined checks](validation.md#verify-pmif-dram-and-board-buses) include
PMIF, EMI, SMI, clocks, I²C and haptic controller readback. Boot 94 passed
118 automated checks, including a touch event. The two sleep and two volume
key checks were skipped. The person holding the phone felt no vibration.
Android was restored and the boot partition hash matched after both runs.

## Component results

| Component | Status | Evidence and limits |
| --- | --- | --- |
| Boot, memory and chip ID | Works | LK starts Linux. All eight CPUs come online. Linux sees 12 GiB of RAM and detects the MT6885 family. Bash, uname and dmesg run from the initramfs. |
| CPU | Works | All eight cores entered PSCI idle. The four A55s scaled from 500 to 2000 MHz and the four A77s from 730 to 2600 MHz. Both reached their maximums under schedutil with one worker pinned to each core. |
| CPU interconnect (CCI) | Works | The CCI tracked both cluster votes across 520 to 1540 MHz. Build 169 also passed a [one-step CCI undervolt](power.md#what-the-handset-tests-cover) at all 16 operating points. The shared supply followed the higher of the A55 and CCI requests. |
| PMIF and MT6315 | Works in timed tests | SPMI channel 2 controls the CPU and CCI on USID 6 and the GPU on USID 7. All CPU selector checks passed. GPU settings changed from 625 to 750 mV and back. |
| DRAM and EMI | Works in timed tests | Build 169 exercised all five [manual rates](power.md) in both directions at each VCORE floor and checked a 16 MiB pattern after every step. Raising either CPU cluster drove DRAM from 1534 to 3733 MT/s and back. The optional [VCORE gear 2](power.md) reached 650 mV on this phone and rose to 725 mV at 3733 MT/s. |
| [Suspend-to-idle](power.md#supported-sleep-policy) | Works | RTC, power-key and modem wake passed. Diagnostic 219 repeated three RTC wakes at 31.0–31.4 seconds. Diagnostic 220 fixes stale USB state after unplugging and passes automatic suspend with normal services and AOD enabled, recording 44.7 seconds asleep. All eight CPUs entered, with zero suspend failures, stalls and oopses. Battery-drain improvement remains unmeasured. Optional suspend-to-RAM testing is paused. |
| Display | Works | DRM v2 drives the 1080 × 2400 console and Denial. Boot 126 measured 60.22 and 90.28 Hz vblank. The owner confirmed smooth wake and direct mode changes without tearing. A full modeset briefly blanks the panel. Brightness read back as 400 and 640 on boot 61. |
| [Always-on display](display-port.md#display-off-completion-and-fingerprint-wake) | Works | The owner confirmed clock visibility, wake and camera cutout placement. Boot 210 completed 21 display-off requests in 54–80 ms without timeouts. Standby power draw remains unmeasured. |
| Touch and volume keys | Works | Samsung S6SY792 touch and both volume keys delivered events on boot 28. The power key toggled the Denial screen and the user verified wake. |
| GPU | Works in Denial | Panfrost G77 completed WRITE_VALUE jobs across runtime suspend. The clock and voltage changed between 350 MHz at 625 mV and 836 MHz at 750 mV. PanVK enumerated Mali-G77 MC9. Denial rendered at least 100 Vulkan frames with the G77 model correction. |
| MDP and video power | Works in timed tests | MDP shuts off at idle and wakes on demand. Both decoder and both encoder clock controllers and all four video SMI larbs passed three runtime PM cycles each on boots 61, 62 and 68. The MDP protection timeouts did not recur. |
| [Clocks, SMI and CMDQ](board-buses.md) | Works for enabled board hardware | Diagnostic 304 verified 457 clocks with no orphans or enabled zero-rate clocks. Both GCEs completed 10,000 guarded, chained command packets each while nine clock/arbiter devices passed 100 runtime power cycles apiece. All seven SMI arbiters returned restored configuration. Maximum multimedia bandwidth remains uncharacterized. |
| Hardware JPEG | Works in diagnostics | Boots 77 and 153 each completed two V4L2 round trips at 128 × 128 with opposite luma patterns. |
| [H.264 and HEVC encoding](video.md) | Partial | On build 156, VENC0 encoded 366 pictures per codec from 320 × 256 NV12. Independent software decoding reproduced both patterns. Only all-intra Baseline and Main modes have been tested. Releases 11 and 12 omit this path. |
| H.264, HEVC and VP9 decoding | No hardware frames yet | On build 153, the service opened all three decoder sessions, parsed each 8-bit header and closed cleanly. Decoded pixels still need hardware completion and independent checks. |
| UFS | Works | The ext4 userdata root grew to 220 GiB. The account and display settings survived reboot. |
| USB | Partial | ACM and a read-only 64 MiB FAT RAM disk enumerate. The host read UNAME.TXT. USB ECM carried a live shell and data. Diagnostic 201 supplies about 5 V and receives mouse and keyboard input with the PHY disconnect threshold set to eleven. Diagnostic 203 rechecks transient MT6360 Ra reports, and the owner confirmed mouse input in both orientations. A 125-second CC1 monitor kept the hub and receiver attached. Diagnostic 204 binds all receiver interfaces with raw HID enabled. Longer CC2 attachment, storage transfers and daily-use release integration remain to be checked. See [USB bring-up](usb.md). |
| [Pinctrl, GPIO and I²C](board-buses.md) | Works for enabled board hardware | All 227 pin definitions and 2,082 register fields match MT6885. Readback covers 220 physical pins and GPIO v2 covers all 227 lines. Diagnostic 304 completed 900 read-only transactions across nine AP buses with successful kernel completion traces. All 14 expected clients bind. AP I²C1 remains SCP-owned, and I²C10–13 remain unwired in this board description. |
| [Battery and thermals](battery-sensors.md) | Working for tested Linux paths | Build 305 verified 18 thermal zones and activated/released cooling on all ten CPU/GPU passive zones. Gauge charge events arrived in 531–546 ms during a reversible pause, with unchanged current limits. Sustained charging, adapter coverage and battery life remain separate measurements. |
| Speaker and microphone | Working in Denial | The listener approved the music profile on boot 131. On boot 132 the EQ and limiter loaded automatically. The TFA9874 bottom speaker and MT6359 main mic ran together at 48 kHz. Both stereo test tones reached the mic through the mono speaker. [Repeat the check](phonewave.md#check-the-speaker-and-microphone). |
| Other audio paths | Unverified | Voice calls work. The individual earpiece, secondary mic and wired headset routes need separate tests. |
| Torch | Works | The owner confirmed light output on the handset. |
| Notification LED | Absent | The owner confirmed the handset has no notification LED. |
| Vibration | Failing | On I²C9 the AW8697 identified itself, verified RAM contents and returned state 0x7 for an 80 ms request. No pulse was felt on boot 94. |
| Wi-Fi | Working | Gen4m received beacons in both bands. The [single-station configuration](troubleshooting.md#wi-fi-shows-as-disconnected-in-settings) keeps Settings and the active connection on wlan0. Boot 209 passed [four WPA3 reconnects](troubleshooting.md#wpa3-gets-stuck-on-connecting), a radio toggle, a network switch and two rescans. |
| Radio power management | Partial | On boots 85 and 86, the test changed and restored the nl80211 power-save setting on each interface cycle. No AHB RX sleep protection errors appeared. Connected suspend and actual power draw remain untested. |
| Bluetooth audio | Works | The owner confirmed audio playback. On boot 86 hci0 also reported LE features during a Wi-Fi scan. Bluetooth file transfer remains untested. |
| Accelerometer and gyroscope | Works on demand | The LK-staged SCP runs NanoHub. The BMI160 returned changing three-axis readings through IIO. The driver sent factory calibration for acceleration, gyro and light. Continuous streaming remains untested. |
| [Compass](battery-sensors.md#compass-calibration) | Working after calibration | The Linux IIO path now uses magnetic bias fitting and restores its private saved bias. Live movement produced a 42.4 µT field with software confidence 3. A service restart restored a stable heading with provisional confidence 1. Absolute heading error remains unmeasured. |
| [Ambient light](battery-sensors.md#ambient-light-and-colour-data) | Partial | The TCS3701 responded from 30 to 269 raw counts during a cover/uncover and movement check on build 305. Native sensor-service delivery works. Calibrated lux, display-light compensation and automatic brightness remain unverified. |
| [Native GPS L1](gnss.md) | Working | Diagnostic 207 with OpenGPS and dmail. Nine satellites tracked, six orbits confirmed, 396 stable solutions and at least 392 native GeoClue updates. Absolute accuracy and release boot remain unverified. |
| [GPS L5](gnss.md#l5-reception) | Partial | The second receiver reports intermittent L5 locks through the Phonewave device profile. Positions still use L1. |
| Proximity and barometer | Pending | No Linux proximity reading yet. Android's sensor list did not expose a barometer. |
| UART and SPI | Untested | No external loopback or peripheral transfer test. |
| Camera capture | Working | All five modules preview and produce JPEGs. The January 1 package retains about 30 fps normal previews. Boot 223 adds a nonblank 6936 × 9248 main JPEG and about 10 fps full-mode preview. [Camera results](camera.md) include limits and a full-mode startup timeout under investigation. |
| Camera quality | Partial | Main autofocus works and the main, selfie and ultrawide are upright. Four AWB/CCM profiles are installed. The full-mode Bayer phase is corrected in boot 223. Appearance, noise and fringing still need visual checks. |
| Camera 60 fps | Partial | Main raw and reduced-resolution processed preview reached 59.99 fps. The selfie sensor also reaches 59.99 fps, with processing still around 30 fps. App recording and portrait calls need device validation. |
| Cellular service | Works | The SIM registered on 4G without a radio restart on boots 138–140. The owner confirmed 5G, mobile data, voice calls and SMS. [Radio setup and polling](phonewave.md#check-cellular-registration) recover from an early rejection. VoLTE and long-term signal stability remain unverified. |
| [Fingerprint](fingerprint.md) | Working, owner-confirmed | Goodix G3s enrollment and unlock work. Boot 210 restored brightness after all 17 contacts, including two cancellations. The extended rejection, rotation and suspend tests remain unrecorded. |

## Interpreting power results

During Droidloom startup on diagnostic build 164, CPU 0 repeatedly handled
storage interrupts while a frequency change was running on the 26 MHz
reference. GPU jobs timed out while their interrupt thread waited. The
clock driver now parks one PLL at a time and masks local interrupts only
around register writes, verification and PLL settling. Two starts on
build 166 and one each on builds 167, 168 and 169 completed without the
previous GPU timeouts. Builds 167 and 169 passed 75-second capacity and
timer checks with zero RCU stalls or kernel oopses. The earlier full freezes have separate histories.

**Droidloom startup lockup fixed in Gen4m.** On diagnostic image 143,
a GICv3 pseudo-NMI reached the stalled CPU 6. Android was configuring
the IPv4 address of its virtual Ethernet interface named `wlan0`. The
MediaTek Wi-Fi notifier matched the name and treated an unrelated
interface's private data as its own. The trace went from `netdev_event`
through `kalSetNetAddressFromInterface` and `kalIoctlByBssIdx` to a spin
lock inside `down_interruptible`. Ordinary interrupts were masked.

Kernel commit `07f0c69ad` checks the interface operations before reading
private data. Four observed starts of image 146 (kernel build 47) completed
with zero RCU stalls, kernel oopses or failed system services. Every boot
used all 16 frequency steps on each cluster, with schedutil, PSCI idle,
thermal protection and no Droidloom CPU quota. The Android virtual link
acquired IPv4 while host `wlan1` was up. [Isolated tests](validation.md#check-wi-fi-notifications-during-android-startup)
completed 640 IPv4 add/remove cycles in five runs. The last two boots used
the [packaged Android graphics drivers](mesa-g77/android/README.md).

A Panfrost scheduler timeout occurred on the first run before installing
the Android package. The following three boot journals showed none. The
highest sampled CPU sensor reading was 95.3°C during startup. Thermal
scaling reduced the clock limits under load. Longer use still needs
observation. The older logs lack a backtrace from the stalled CPU, so
the same cause cannot be assigned to every previous freeze.

**Earlier observations.** Two of the 64 saved
boot journals reviewed through image 141 recorded an RCU stall. CPU 5
stalled on image 130 during audio work and CPU 6 stopped answering
backtrace requests on image 136 during modem work. The modem continued
reporting registration during the second stall. These boots used
different builds and workloads, so the count does not estimate a failure
rate. The separate CMDQ fix protects the display timeout reporting path
when platform debug callbacks are missing.

On image 141, synchronous full-range changes from the local cluster
typically took 1.9 ms on the A55s and 2.1–2.2 ms on the A77s. The board
had declared 0.5 ms. Image 142 sets a 3 ms transition budget and the
default schedutil interval becomes 4.5 ms. All 16 operating points on
both clusters were used. Eight pinned workers verified 10,921 integer
calculation bursts during a 14-second test. Named CPU sensors peaked at
47.3°C during that test. The next ordinary boot reached 84.5°C briefly
during startup and completed without a stall.

The following restart (142c) reproduced the freeze. The
[CPU monitor](validation.md#watch-cpu-activity-on-phonewave) recorded
CPU 3's timer count at 5,842 from 23.68 seconds through the first
nonzero RCU stall count at 44.68 seconds. All seven other counters
advanced. Both clusters were below the 80°C passive threshold at the
first sample in that interval. USB pings continued while new SSH logins
timed out. CPU 3 is a Cortex-A55. The evidence spans both clusters and
does not establish hardware failure, a thermal shutdown or a modem fault.
The timing correction alone did not prevent the freeze.

On boot 60, bit 19 in both SPM power status registers cleared after
unused clock cleanup and returned when the codec tests started. MDP no
longer needs a permanent power vote. Actual battery savings remain
unmeasured. See [power and performance references](references.md#power-and-performance).

LK places the kernel at 0x40080000, which produces a nonfatal alignment
warning. The CPU tests used MT6885T sign-off voltages from 650 to 1000 mV.
SRAM stayed 100 to 200 mV above the corresponding processor supply at the
sampled points. The [power tests](power.md) also verified a temporary
6250 µV reduction on each CPU cluster, the CCI and the GPU. These readings are
programmed selectors. Per-die EEM tuning, sustained thermal behavior and
battery life remain unverified. Suspend-to-idle is supported and optional suspend-to-RAM experiments are
paused. Check battery current and charge over time to characterize charging.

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

## Release 15 power and charging checks

Release 15 uses stock voltage offsets and restores automatic charging before
sleep. The release image has no diagnostic login. CPU and CCI sweeps on
builds 176 and 177 completed 320 paired frequency requests across all 16
operating points. The timed checks reported no RCU stalls or kernel oops.
Long-term CPU stability still needs ordinary daily use.

The MP2650 supplies the live charging phase to the battery driver. An input
interrupt starts immediate sampling followed by five 200 ms checks while
ACOK settles. A reversible charging-pause check measured battery change
events within 549 ms. The owner subsequently confirmed that the delayed
charging indicator was fixed with a real cable change.

USB host support is being tested in the optional OTG build. Release 15 is
peripheral-only. Diagnostic 203 receives mouse input in both USB-C orientations
according to the owner. The untouched CC1 check recorded 125 seconds of stable
hub/receiver attachment and 5,580 motion events. Diagnostic 204 enables raw HID,
binds all three receiver interfaces and records another 6,098 motion events.
The owner confirmed operation. Longer CC2 attachment, storage transfers and
daily-use release integration remain to be checked. Android's isolated input
directory still produces ueventd ownership warnings on physical hotplug.
See [USB host bring-up](usb.md) for the test results and remaining checks.
