# OPPO Reno5 Pro 5G on Linux 7.4

This is a RAM-only boot target for the unlocked CPH2201, project 20255,
MT6889Z/CZA. LK boots the kernel directly. Use this build only on this
model. The firmware's root compatible string identifies an entire SoC
family, and the board configuration assumes the CPH2201 memory map.

## Hardware at a glance

These results cover short tests on the CPH2201 with the Arch Linux ARM
initramfs through boot 94. [See the test results](hardware.md)
for measurements and limits.

### 🟢 Working

- LK boot, all eight CPU cores, 12 GiB RAM, chip identification and USB Bash
- CPU idle, voltage and frequency scaling on both clusters, and CCI scaling
- MT6315 processor and GPU voltage control over SPMI
- DRAM scaling from 1534 to 3733 MT/s with CPU demand
- Touchscreen and volume keys
- Accelerometer and gyroscope readings on demand
- Hardware JPEG encoding and decoding, plus video engine power cycling

### 🟡 Partially working

| Component | What works | What remains |
| --- | --- | --- |
| Display | 60 Hz console, Linux logos, brightness and resume | Verify 90 Hz |
| GPU | Panfrost jobs, clock changes and voltage scaling | Test Mesa rendering |
| System power | RTC wake from suspend-to-idle | Deep sleep and lower VCORE settings |
| Battery and thermals | Battery and temperature readings | Charging control and sustained load tests |
| Wi-Fi | Passive scans on 2.4 and 5 GHz, power-save toggle | Connect, obtain an IP address and transfer data |
| Bluetooth | Controller responds and reports LE features | Pairing, data transfer and audio |
| Audio | Audio devices register and capture buffer advances | Verify microphone, speaker and headset sound |
| USB | Serial console and read-only file transfer | Writable transfers and OTG host mode |
| UFS | Linux detects the 256 GB storage device | Mount a filesystem and verify writes |
| Compass and light | Raw magnetic field and light readings | Reliable heading, lux conversion and automatic brightness |
| GPIO, pin control and I²C | Nine AP adapters, touch, volume keys, gauge and actuator transfers | Exercise remaining peripherals |
| Clocks, SMI and CMDQ | Both mailboxes bind. Video clocks and arbiters cycle on demand. | Verify multimedia command execution under sustained load |

### 🔴 Not working

- **Vibration** produced no felt pulse on boot 94 despite the AW8697 playback response.
- **H.264 encoding and decoding** both fail when opening a session.

**Untested or unconfirmed** features include the power key, torch, notification
LED, proximity sensor, barometer, GPS, UART, SPI, camera, modem and fingerprint
reader. The phone may lack a barometer or notification LED.

## Documentation

For a first boot, read the [build guide](build.md) and the
[restore procedure](boot.md#5-restore-the-installed-android-boot-image)
before flashing. **A timed reboot leaves Linux installed on the boot
partition.** The original Android image must be restored separately.

| I want to… | Guide |
| --- | --- |
| Prepare the Arch host, back up the handset and choose a target | [Build and package an image](build.md) |
| Flash the boot partition, open USB Bash and return to Android | [Boot and restore](boot.md) |
| Run host checks, extract expdb and interpret a timed boot | [Validation and logs](validation.md) |
| Diagnose a stuck splash, black screen, missing USB or power errors | [Troubleshooting](troubleshooting.md) |
| See measurements, limitations and the boot history | [Hardware results](hardware.md) |
| Trace LK handoff, board selection and driver ownership | [Kernel architecture](architecture.md) |
| Compare the two display paths or investigate 90 Hz | [Display port](display-port.md) |
| Interpret sensor units and calibration | [NanoHub IIO guide](Documentation/iio/mt6885-nanohub.rst) |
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
