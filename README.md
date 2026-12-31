# OPPO Reno5 Pro 5G on Linux 7.4

The port supports the unlocked CPH2201, project 20255,
MT6889Z/CZA. LK boots the kernel directly. Use this build only on this
model. The firmware's root compatible string identifies an entire SoC
family, and the board configuration assumes the CPH2201 memory map.

The [installed Denial Mobile system](phonewave.md) runs Arch Linux ARM from
userdata. The earlier timed test images use a RAM-only shell.

## Hardware at a glance

These results combine timed tests with the owner’s hands-on checks on
the installed Denial system and recent diagnostic builds. [See the test results](hardware.md)
for measurements and limits.

### 🟢 Working

- LK boot, all eight CPU cores, 12 GiB RAM, chip identification and USB Bash
- CPU idle, voltage and frequency scaling on both clusters, and CCI scaling
- [Live CPU, CCI and GPU voltage controls](power.md) over SPMI
- [Automatic or manual DRAM scaling](power.md#set-the-dram-speed) from 1534 to 3733 MT/s and selectable VCORE floors
- Touchscreen, power and volume keys, screen sleep and wake
- [60 and 90 Hz display](display-port.md), console, Linux logos and brightness control
- Wi-Fi internet access and repository downloads under Denial
- SIM detection, automatic 4G registration, 5G, mobile data, voice calls and SMS
- Bluetooth audio and the torch
- [Suspend-to-idle](power.md#supported-sleep-policy) with automatic sleep after USB removal, RTC, power-button and modem wake
- Charger and battery status updates on input changes, confirmed by the owner
- Persistent UFS root, Denial lock screen at boot and Mali-G77 Vulkan rendering
- [Goodix G3s fingerprint](fingerprint.md), confirmed working by the owner in native Denial
- [Bottom speaker and main microphone](phonewave.md#check-the-speaker-and-microphone) with automatic speaker EQ and peak limiting
- [Native GPS L1](gnss.md) in Denial Settings and GeoClue through dmail on diagnostic 207
- Accelerometer and gyroscope readings on demand
- [All five camera sensors](camera.md) deliver previews at about 30 fps and full-mode JPEGs
- Hardware JPEG encoding and decoding, plus video engine power cycling

### 🟡 Partially working

| Component | What works | What remains |
| --- | --- | --- |
| Camera experience | Five sensors, main autofocus, reduced-resolution rear preview at 60 fps, full 64 MP main capture | Visual colour/noise checks, 64 MP startup validation, longer recording, selfie processing and portrait calls |
| [Hardware video encoding](video.md) | H.264 Baseline and HEVC Main each passed 366 frames on diagnostic build 156 | Only 320 × 256 keyframes so far. Other sizes, inter frames and app integration remain open. Releases 11 and 12 omit this driver. |
| Startup stability | Fixed a Wi-Fi lockup and shortened the CPU clock switch during Droidloom startup. | Verify long-term stability. Earlier freezes lack a backtrace from the affected CPU. |
| Power characterization | CPU idle, VCORE scaling and supported suspend-to-idle | Battery life measurements and automatic per-chip voltage tuning remain open. |
| Battery and thermals | Input-change notifications, charge-state reporting and reversible charging pause, cooling response on all ten CPU and GPU zones | Sustained load and battery life tests |
| Other audio paths | Built-in media playback and recording work together | Individual earpiece, secondary microphone and wired headset routes need separate checks |
| [USB](usb.md) | USB network, serial console and read-only storage. Hub, mouse and keyboard input observed. Owner confirms mouse operation in both orientations on diagnostic 203. Raw HID interfaces bind on diagnostic 204 without the no-listeners warning. | Longer CC2 attachment, storage transfers and a daily-use OTG release |
| Compass and light | Raw magnetic field and light readings | Reliable heading, lux conversion and automatic brightness |
| [Additional GNSS capabilities](gnss.md) | GPS L1 positioning, on-demand power control and intermittent L5 signal reports | Sustained L5 tracking, dual-band positioning, reference accuracy, suspend and release validation |
| GPIO, pin control and I²C | Nine AP adapters, touch, volume keys, gauge and actuator transfers | Exercise remaining peripherals |
| Clocks, SMI and CMDQ | Both mailboxes bind. Video clocks and arbiters cycle on demand. | Verify multimedia command execution under sustained load |

### 🔴 Not working

- **Vibration** produced no felt pulse on boot 94 despite the AW8697 playback response.
- **Hardware video decoding** has no frame output yet. H.264, HEVC and VP9 sequence headers parse successfully.

**Unverified** features include VoLTE, Bluetooth file
transfer, proximity, UART and SPI. Long-term cellular
stability needs more observation. Barometer presence remains uncertain.
The handset has no notification LED.

Suspend-to-idle is the supported system sleep mode. Optional suspend-to-RAM
experiments are paused at the owner's request. Their results do not change
the supported sleep status.

## Documentation

Use the [Phonewave guide](phonewave.md) for the installed phone. The
Android restore instructions below apply only to timed tests on phones
that still have Android userdata.

| I want to… | Guide |
| --- | --- |
| Prepare the Arch host, back up the handset and choose a target | [Build and package an image](build.md) |
| Flash the boot partition, open USB Bash and return to Android | [Boot and restore](boot.md) |
| Run host checks, extract expdb and interpret a timed boot | [Validation and logs](validation.md) |
| Diagnose a stuck splash, black screen, missing USB or power errors | [Troubleshooting](troubleshooting.md) |
| See measurements, limitations and the boot history | [Hardware results](hardware.md) |
| Trace LK handoff, board selection and driver ownership | [Kernel architecture](architecture.md) |
| Select a DRAM speed, adjust voltage or restore defaults | [Power controls](power.md) |
| Test VENC0 and check the decoder status | [Hardware video](video.md) |
| Compare the two display paths or check refresh rates | [Display port](display-port.md) |
| Interpret sensor units and calibration | [NanoHub IIO guide](Documentation/iio/mt6885-nanohub.rst) |
| Check fingerprint detection, native PIN setup and remaining tests | [Fingerprint bring-up](fingerprint.md) |
| Check the native GPS transport and positioning engine work | [GNSS bring-up](gnss.md) |
| Find a host utility or initramfs test | [Tool reference](reno5pro/README.md) |
| Review device tree schemas and related implementations | [Bindings](Documentation/devicetree/bindings/) and [port references](references.md) |

## Workspace layout

Keep `linux-7.4/` and `docs-mt6889/` side by side in the project directory.
Boots 89 and 90 used the five CPU commits through `768752ba7` on `mainline/mt6889`
with the tools on `mt6889/docs`. The earlier `clean/mt6889` baseline at
`631ed06eb` has divider-only CPU scaling.
The project-level `reno5pro` symlink points to [the tools](reno5pro/).
Run host commands from the project directory. Running `test.sh` flashes the boot partition.

The [device tree schemas](Documentation/devicetree/bindings/) and
[IIO documentation](Documentation/iio/) mirror paths in Linux 7.4.
They are complete files, including the port's updates to existing files.
For schema checks, overlay this repository's `Documentation/` directory
on a disposable copy of the kernel tree. A normal build needs no overlay.

The original history through `530579303` is on `mainline/mt6889-old`.
The separate `old/mt6889` backup also contains the paused CPU, DRAM,
sleep and display experiments. Boots 88 through 90 tested the CPU changes
separately from the experimental DRAM, sleep and display changes.
