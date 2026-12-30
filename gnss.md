# Native GPS on the Reno5 Pro

[Overview](README.md) · [Hardware results](hardware.md)

## What works

GPS L1 C/A works on the MT6889 Reno5 Pro with diagnostic boot 207,
`opengps-mt6885 0.2.0-1` and Phonewave dmail commit `dbfc557`. Denial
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

## Runtime and installation

The standalone `opengps-mt6885` repository contains the Rust receiver,
source tests, wire-format specification, units and `arch/PKGBUILD`.
Its README describes extracting the verified L1 E1 image from an owned
stock library. The package excludes proprietary firmware. Keep the image
at `/var/lib/opengps-mt6885/mt6885-l1-e1.bin` with mode 0600.

1. Boot a kernel providing `/dev/gpsdl0`. The other exposed nodes,
   `/dev/gpsdl1` and `/dev/gps_emi`, are unused by this service.
2. Install the receiver package and firmware, then enable
   `opengps-mt6885.socket`. The socket starts before dmail. The receiver
   service activates only when a location client subscribes.
3. Use a Phonewave build with the MT6885 dmail backend. The device boot
   build copies dmail to the boot image. On the current phone an override
   in `/etc/systemd/system/dmail.service.d/zz-opengps-mt6885.conf` selects
   `/usr/local/lib/opengps-mt6885/dmail` without flashing. Remove this
   override when switching to a boot image with the updated service. A
   dmail restart interrupts cellular service briefly.
4. In Denial Settings open Location, or run a native GeoClue app. The
   existing dmail socket `/run/dmail/nmea.sock` supplies GGA and RMC to
   GeoClue. The private `/run/opengps-mt6885/location.sock` supplies the
   receiver's binary reports to dmail. The location interface is
   `org.dmail.Location1` at `/org/dmail`.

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
FE08 followed by 50 acknowledged FE0C transfers. The service handles
FE42 temperature, FE29 measurements, FE2B navigation and FE2C clock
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

Six Rust receiver tests, 36 Python tests and 225 dmail library tests
passed. Remaining checks include known-point accuracy, repeated outdoor
cold starts, movement, suspend and resume, battery use and a boot with
the integrated release image. L5 and additional constellations are
outside the current implementation.
