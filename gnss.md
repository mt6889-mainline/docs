# Native GPS on the Reno5 Pro

[Overview](README.md) · [Hardware results](hardware.md)

## What works

GPS L1 C/A positioning works on the MT6889 Reno5 Pro with diagnostic
boot 207. OpenGPS 0.3.2-1 also tracks L5 and sends a separate signal
entry to Denial through Phonewave dmail. The solver uses L1 alone.
L5 lock has been intermittent.

## L1 field results

The first native tests used OpenGPS 0.2.0-1 and dmail at `dbfc557`. Denial
Settings reports satellite reception. The native GeoClue demo received
positions from the phone's GPS without Android or network assistance.
The receiver starts cold. Indoors it can hear satellites without acquiring
enough clean data for a position.

| Test | Result |
| --- | --- |
| Python reference under open sky | Peak 10 synchronized satellites, 7 confirmed orbits, 274 stable solutions |
| Rust service with limited sky | Peak 5 tracked, only 2 confirmed orbits, no fix |
| Same Rust session with open sky | Peak 7 synchronized, 6 confirmed orbits, 264 stable solutions |
| dmail D-Bus | Sampled `fixed` with 4–5 satellites used. Returned to `searching` after loss of sky. |
| GeoClue | At least 260 position updates. The first arrived 572 seconds into a mixed indoor and outdoor session. |
| Release and reacquire | Two cycles with two concurrent NMEA readers. A single process served both and powered down after the last disconnect. |
| Cellular service | Registered after the dmail restart and after the GPS tests. |

The time to first update includes time spent indoors. No independent
reference was used to measure accuracy. No coordinates or raw user
measurements are included. The full Rust session used 1.165 seconds of
process CPU time over 20 minutes 33 seconds and peaked at 10.6 MiB of
service memory. These measurements exclude the DSP and do not measure
battery drain.

## L5 reception

OpenGPS 0.3.0-1 and dmail at `d1ab1bf` introduced the second GPSDL link.
OpenGPS 0.3.2-1 schedules both receivers for the same millisecond tick.
It pairs observations of the same satellite within two milliseconds of
one another. A missed L5 report leaves the L5 fields empty. If the
second receiver cannot start, OpenGPS releases both links and retries L1.

| Test | Result |
| --- | --- |
| Initial diagnostic | 11 L5 lock observations across three satellites. Ten observations coincided with an L1 lock. Peak concurrent L5 count of one. |
| 0.3.0-1 outdoors | Nine L1 satellites, six confirmed orbits, 396 stable solutions and at least 392 GeoClue updates. No L5 locks. |
| 0.3.1-1, about one minute outdoors | Four paired observations, one within 100 m. Three D-Bus samples included L5. Three confirmed orbits and no position fix. |
| Common clock check | 75 of 76 receiver updates shared an exact tick. The initial difference was 2 ms. |
| 0.3.2-1, receiver restarts | Four reports per session for OGP2, OGP1 and OGP2 in sequence. The receiver stopped after each disconnect. |
| 0.3.2-1, L5 device hidden in an isolated test | The same client received four valid L1-only OGP2 reports. The receiver stopped normally. |
| 0.3.2-1 with the Reno device profile, about six minutes outdoors | Six L1 satellites, four confirmed orbits, 145 stable solutions and 145 GeoClue updates. Ten dmail samples included L5. Cellular service stayed registered at both checks. |

The profile test included indoor time before and after the outdoor interval.
Across the entire session, 740 of 741 updates had identical clock ticks.
There were 13 L5 lock reports and 12 paired measurements. Three pairs
agreed within 100 m, one within 30 m. No satellite had two consecutive
seconds within 100 m. The receiver switched off after the client exited.

dmail exposes one entry per signal in `Satellites`. A satellite with two
signals adds one to `SatellitesTracked`. Only signals that contributed to
a published fix have their `used` bit set. The receiver logs aggregate
counts. `simultaneous` counts matching clock ticks even with no signal.
`paired` counts matched code measurements. `within_100m` and `within_30m`
compare the bands' code delays. Neither measures position accuracy.

## Runtime and installation

The standalone `opengps-mt6885` repository contains the Rust receiver,
source tests, wire-format specification, units and `arch/PKGBUILD`.
Its README describes extracting the verified L1 E1 image from an owned
stock library. The package excludes proprietary firmware. Keep the image
at `/var/lib/opengps-mt6885/mt6885-l1-e1.bin` with mode 0600.

1. Boot a kernel providing `/dev/gpsdl0` for L1. For L5, also provide
   `/dev/gpsdl1` and extract `mt6885-l5-e1.bin` using `--extract-l5`
   into the same private firmware directory. The next GPS session selects
   dual reception when this file is present. The service leaves
   `/dev/gps_emi` alone.
2. Install the receiver package and firmware, then enable
   `opengps-mt6885.socket`. The service starts on demand.
3. Use Phonewave dmail at `3f68c8b` or later with the Reno profile from
   `18bbd2d`. The device build includes both in the boot image. The profile
   selects OpenGPS independently of the AT modem. The first subscriber
   opens the socket. dmail retries if the receiver starts later.
4. In Denial Settings open Location, or run a native GeoClue app. The
   existing dmail socket `/run/dmail/nmea.sock` supplies GGA and RMC to
   GeoClue. The private `/run/opengps-mt6885/location.sock` supplies the
   receiver's binary reports to dmail. The location interface is
   `org.dmail.Location1` at `/org/dmail`.

The file `devices/cph2201/boot/tail/dmail/device.toml` keeps the existing
`[at]` section and selects the receiver with this additional table.

```toml
[opengps]
socket = "/run/opengps-mt6885/location.sock"
```

Install the new binary and profile together. Older dmail versions reject
unknown tables, which could also prevent cellular service from starting.
A local `/etc/dmail/device.toml` replaces the entire boot profile.

Diagnostic 207 uses `/etc/systemd/system/dmail.service.d/zz-opengps-mt6885.conf`
to run the tested binary and mount the corresponding profile read-only
inside dmail. The pair lives in `/usr/local/lib/opengps-mt6885/18bbd2d/`.
Remove the test override when switching to an image that includes both.
Restarting dmail briefly interrupts cellular service.

Use these commands to check status without printing a position.

```sh
for field in State SatellitesTracked SatellitesUsed; do
    busctl get-property org.dmail /org/dmail org.dmail.Location1 "$field"
done
journalctl -b -u opengps-mt6885.service -o cat
```

`off` is normal without subscribers. `unavailable` means dmail could not
select or reach the receiver. Check the actual running dmail binary,
GPSDL device, local firmware and systemd socket. A second GPSDL open and
close can interrupt the original owner. Use the shared service instead.

## MT6885 firmware preparation

The local `opengps-mtk` branch `mt6885/native` now contains a separate
`opengps/fw6885.py` extractor and download planner. Ghidra 12.2 analysis
of the stock library identified three L1 and three L5 firmware variants.
Each image is checked against its complete SHA-256 and its header word
count. Firmware bytes and decompiled vendor code are excluded from Git.

| Variant | L1 payload bytes | L1 chunks | L5 payload bytes | L5 chunks |
| --- | --- | --- | --- | --- |
| E1 CW | 66,352 | 81 | 36,650 | 42 |
| E1 H | 69,808 | 50 | 36,640 | 28 |
| E1 | 69,670 | 50 | 36,624 | 28 |

The supported configuration uses the E1 L1 image, ioctl 11 returning
`0x21` for co-clock buffer 2 and a 26 MHz reference. The ROM accepts
FE08 on both links before 50 acknowledged L1 and 28 L5 FE0C transfers.
The service handles FE42 temperature, FE29 measurements, FE2B navigation and FE2C clock
reports. FE05 reset returns the DSP from WORK to RST and then OFF on
close. This sequence passed on the phone.

## Tests and limitations

Run the Rust tests in the standalone tree and the Python tests from the
workspace root. Both suites use synthetic data. The Python reference is
based on the MT6750 OpenGPS engine. Its original STP device transport
and the MT6750 board power sequence are unsuitable for MT6885 GPSDL.

```sh
export TMPDIR="$PWD/.work/tmp"
(cd opengps-mt6885 && cargo test --locked)
PYTHONDONTWRITEBYTECODE=1 python3 docs-mt6889/reno5pro/check-opengps.py
(cd phonewave/services/modem/dmail && cargo test --locked --lib)
```

Eleven Rust receiver tests, 36 Python tests and 228 dmail library tests
passed. All 14 Phonewave device profiles loaded. Only the Reno selected
OpenGPS. Remaining checks include known-point accuracy, repeated outdoor
cold starts, movement, suspend and resume, battery use and a boot with
the integrated release image. Additional constellations remain unsupported.
