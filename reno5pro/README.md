# Reno5 Pro tool reference

[Overview](../README.md) · [Build](../build.md) · [Boot and restore](../boot.md) · [Validation](../validation.md)

Run host commands from the project root with `T=docs-mt6889/reno5pro`.
The build and test scripts accept the [seven target names](../build.md#choose-one-target).
Only `test.sh` and `restore.sh` write the handset boot partition.

## On the phone

[voltage.py](voltage.py) is installed as cph2201-voltage in the boot
image. See [DRAM speed and voltage controls](../power.md) for automatic
scaling, timed changes, readback and reset.

[check-cci.py](check-cci.py) exercises a temporary CCI undervolt and
both CPU clusters. See [test conditions and recovery](../power.md#repeat-the-cci-check)
before running it.

## Host commands

| Tool | Function | Device access |
| --- | --- | --- |
| [check-eem.py](check-eem.py) | Compare the saved stock EEM tables and high-bank mapping with a kernel build | Offline |
| [backup.sh](backup.sh) | Save and verify the installed boot partition, serial and live FDT once | Reads rooted Android |
| [sensor-calibration.sh](sensor-calibration.sh) | Read and verify the factory light, accelerometer and gyro words twice | Reads rooted Android |
| [radio-firmware.py](radio-firmware.py) | `collect` stores a radio manifest and handset files. `install` stages verified copies into the ramdisk. | Android during collection |
| [vcu-tools.py](vcu-tools.py) | Collect and verify ARM32 service dependencies. Use `install --firmware-only` for the two VENC0 firmware files. | Android during collection |
| [video-tools.sh](video-tools.sh) | Stage the [video diagnostics](../video.md) with matching kernel headers, service files and test binaries. | Local |
| [check-venc.py](check-venc.py) | Decode H.264 or HEVC with FFmpeg and compare every picture with the patterns or a supplied NV12 file. | Local |
| [phone-tools.py](phone-tools.py) | Cache the Termux shell, commands and linker for `test` and `shell` | Reads Android for missing files |
| [build.sh](build.sh) | Configure, compile, check handoff, package, sign and hash a target | Local for prepared Arch targets |
| [check-handoff.sh](check-handoff.sh) | Test kernel FDT conversion using `RENO_DISPLAY` and the saved Android tree | Local |
| [watch.py](watch.py) | Monitor host sysfs for the matching ACM device for a specified number of seconds | Observes USB enumeration |
| [test.sh](test.sh) | Verify Android and image state, enter LK, flash the selected image and reboot | **Writes boot** |
| [restore.sh](restore.sh) | Verify the saved backup and fastboot target, then flash the original boot partition and reboot | **Writes boot** |
| [extract-log.py](extract-log.py) | Read a 20 MiB expdb file and optionally compare it with an earlier dump | Local |
| [check-boot.py](check-boot.py) | Read one extracted log. Use `--help` for optional test requirements. | Local |

## Board-bus diagnostics

The [board-bus guide](../board-buses.md) describes the current validation.

| Tool | Function |
| --- | --- |
| [check-board-buses.py](check-board-buses.py) | Compare pin tables, inspect live GPIO/I²C/clock bindings and optionally cycle idle video and camera PM devices |
| [stage-board-test.py](stage-board-test.py) | Temporarily stage [cmdq-selftest.c](cmdq-selftest.c) for one diagnostic build and restore source files afterward |
| [exercise-board-buses.py](exercise-board-buses.py) | Run bounded private-RAM CMDQ tests on both engines, known I²C reads, SMI configuration checks and optional completion-only tracing |
| [test-board-buses.py](test-board-buses.py) | Run 23 synthetic parser, live-state fixture and staging tests on the host |
| [test-smi-runtime.py](test-smi-runtime.py) | Exercise the actual SMI get helper against simulated runtime-PM results |
| [test-smi-sleep.py](test-smi-sleep.py) | Exercise sleep acknowledgements, timeouts and reference preservation with mocked registers |

## Battery and sensor diagnostics

See [battery, thermals and board sensors](../battery-sensors.md) for measured
results, safety limits and the distinction between raw light and calibrated lux.

| Tool | Function |
| --- | --- |
| [check-battery-thermal.py](check-battery-thermal.py) | Read battery, charger, thermal and sleep state. Log without wake alarms or summarize an existing JSON-lines log. |
| [check-cooling.py](check-cooling.py) | Opt-in passive cooling checks with trip restoration. Leaves critical trips unchanged. |
| [check-charge-events.py](check-charge-events.py) | Opt-in reversible charging pause to measure charger and gauge notifications. Restores automatic charging. |
| [test-battery-thermal.py](test-battery-thermal.py) | 22 host tests for units, elapsed time, exclusions, event parsing and restoration. |
| [test-nanohub.py](test-nanohub.py) | Compile and exercise the actual kernel NanoHub decoder and IIO callback, with optional sanitizers. |
| [check-nanohub.py](check-nanohub.py) | Read 80 live sets of the four RGBW words, compare the legacy light alias and check inertial and magnetic access. |

## Build helpers

| Source | Responsibility |
| --- | --- |
| [env.sh](env.sh) | Source in Bash to set the workspace, LLVM toolchain, build directory and DTB name. Defines `kernel_make`. |
| [ramdisk.sh](ramdisk.sh) | Create temporary root, install userspace, compile static helpers using kernel headers and nolibc, and emit a gzip-compressed newc archive. |
| [arch-root.py](arch-root.py) and [arch-root.sha256](arch-root.sha256) | Fetch, verify and select the pinned Arch Linux ARM commands and libraries. |
| [pack.py](pack.py) | Assemble the v2 payload from the verified stock template and selected build. The enclosing build script adds AVB metadata. |

## On the phone

On installed Phonewave, [check-cpu.py](check-cpu.py) records
[CPU startup activity](../validation.md#watch-cpu-activity-on-phonewave)
under the normal account. [check-sleep.py](check-sleep.py) reads the
sleep policy and compares CPU idle and interrupt counters without
changing settings or requesting suspend. See the
[sleep policy](../power.md#supported-sleep-policy) for its limits.

[test-mtu3-role.py](test-mtu3-role.py) compiles the actual kernel USB role
and sleep callbacks against [mock hardware](test-mtu3-role.c) on the host.
It checks detach, reconnect, host handover and failure recovery. Pass
`--sanitize` for address and undefined-behavior checks, or `--revision`
with a kernel commit to test that version. Temporary builds stay in the
workspace's `.work/usb-disconnect-tests` directory.
Run [check-audio.py](check-audio.py) with
`--play` to [measure the speaker and main mic](../phonewave.md#check-the-speaker-and-microphone).
The tools below run in the earlier test ramdisk.

| Source | Invocation and limits |
| --- | --- |
| [init.c](init.c) | Static `/init`, USB setup, display, hardware checks, shell lifecycle and reboot request |
| [transfer.sh](transfer.sh) | `transfer list`, `get NAME`, `put PATH` and `attach` on the Arch RAM disk. [Eject on the host first](../boot.md#optional-ram-disk-transfer). |
| [sensors.sh](sensors.sh) | `sensors` on an Arch NanoHub profile. Reports raw three-axis and light readings. |
| [test-bt.c](test-bt.c) | Timed controller version, address and LE checks |
| [test-wifi.c](test-wifi.c) | Timed station, power-save and passive scan checks without association |
| [test-jpeg.c](test-jpeg.c) | Encode and decode two synthetic V4L2 JPEG frames |
| [test-vcu-dma.c](test-vcu-dma.c) | Verify VCU work buffers before the service claims the device |

PID 1 schedules the timed checks above. Starting a second copy can
interfere with those results. Run [test-venc.c](test-venc.c) manually
with stdout redirected to a file. The Phonewave-only [vcu-probe.sh](vcu-probe.sh)
checks fresh kernel messages for each private service session.
The C files are compiled for the phone during the build.

For the USB host experiment, set RENO_OTG=1 when using phonewave.sh. It
selects the OTG fragment and the matching embedded board tree. RENO_VIDEO=1
and RENO_OTG=1 currently select different diagnostic board variants and
cannot be used together. Run python3 docs-mt6889/reno5pro/check-usb-otg.py from the
project root to check MP2650 output sequencing and injected I2C failures
without accessing hardware. Run python3 docs-mt6889/reno5pro/check-usb-role.py
for the MT6885 controller lifecycle and role-ordering checks. The physical mouse check remains separate. See [USB host bring-up](../usb.md)
for the measured failure and current test procedure.
