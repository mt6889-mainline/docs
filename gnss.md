# Native GNSS bring-up

[Overview](README.md) · [Hardware results](hardware.md)

## Current status

GNSS is partially implemented. Diagnostic 207 exposes `/dev/gpsdl0`,
`/dev/gpsdl1` and `/dev/gps_emi`. Link open and close cycles have passed,
but satellite reception and a position fix have not been demonstrated.
The device nodes alone do not provide NMEA or a location.

GPS must operate as an Arch Linux service independently of Droidloom.
No positioning engine has been installed or started for this bring-up.
The existing Android GNSS service does not establish native receiver
support. Denial and Droidloom were both left running during this review.

## Reference review

The local `opengps-mtk` tree was reviewed at
`c759ebdd30a5a3da8e57f39a450f2145cd8eb45c`. It contains a Python and
NumPy positioning engine, satellite navigation message decoders,
firmware extraction and loading, NMEA output, and a systemd service. Its
README reports development on MT6750 with an MT6625L RF front end.
Its supported positioning signals are GPS L1 C/A and less-tested GLONASS.
This does not establish support for the MT6889 L5 receiver.

The local `mt6750-connsys` tree was reviewed at `3c9b988`. Its GPS driver
is useful for stream ownership, poll, reset notification and lifecycle
handling. Its board power sequences, registers and LNA GPIO assignment
belong to a different platform. Keep the MT6885 GPS data-link driver as
the hardware reference for this phone.

| Area | Reference implementation | MT6889 integration work |
| --- | --- | --- |
| Kernel transport | MT6750 WMT/STP GPS stream at `/dev/stpgps` | Our driver uses two GPS data links and DMA. A filename substitution does not validate their protocol. |
| Timed reads | `select()` followed by a stream read | The current GPS data-link file operations have no poll callback. Their receive path waits internally. Add and test readiness handling or use an explicitly cancellable reader before using the existing Python transport. |
| Firmware | One SHA-256-identified 61,440-byte MT6755 image | The stock MT6889 `libmnl.so` is not recognized by the extractor. Identify the correct L1 and L5 images and their download sequence. |
| Clock and configuration | MT6750 FE08 fields and oscillator model | Derive MT6885 configuration and RF calibration from our stock implementation. The current co-clock ioctl returns `0x21`, while the reference board uses `1`. |
| Measurements | FE29, FE2B and FE3B layouts from the reference receiver | Verify MT6889 replies and measurement layouts before reusing the decoders and solver. |
| Native output | NMEA through a pseudo-terminal for gpsd | Suitable integration target once real receiver measurements and fixes work. GeoClue and application delivery need separate validation. |

The `mt6750-connsys` legacy `gps-up.sh` example uses an old stock Android
engine in a chroot. The open Python engine in `opengps-mtk` is the
candidate for a native implementation. Neither example has been
deployed on this phone.

## Checks performed on December 30, 2026

All 17 `opengps-mtk` test functions passed on the Arch x86-64 host using
NumPy 2.5.3. These use synthetic inputs and cover the stream codec,
navigation message decoding, almanac and position solvers. The host
lacked pytest, so the check below ran the fixture-free test functions
through Python's standard unittest runner. ARM64 execution remains open.
The phone currently has Python but no NumPy.

```sh
export TMPDIR="$PWD/.work/tmp"
PYTHONDONTWRITEBYTECODE=1 python3 docs-mt6889/reno5pro/check-opengps.py
```

The original MT6755 extractor's `find()` function returned `None` for the phone's stock
`vendor/lib64/libmnl.so`. The file SHA-256 is
`b727274735c97ee4710165c907b590695a53fcc699c426d247ff5840230908a9`.
Three occurrences of the reference firmware prefix were found, but none
matched the supported image hash. A shared prefix is insufficient to
choose an image or its size. The library includes MT6885 L1 and L5 DSP
identification strings. No image was downloaded to either GPS link.

No network assistance was fetched and no location was collected. No
boot image, service configuration or running radio service was changed.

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

These counts include the stock loader's splits for escaping `0xaa` and
`0xde`. Both non-CW L5 variants require 28 chunks. Dividing their payload
into 1,400-byte blocks alone would give 27. The correct variant selection
and RF configuration for this particular phone still need verification.
No variant is selected automatically for extraction.

The stock daemon's clock conversion was also traced. The observed kernel
flag `0x21` means GPS co-clock on buffer 2 and becomes initialization
mode byte `0xfe`. This is a configuration mapping. The reference frequency
and RF calibration still need validation against the device.

All six images were identified in the device-owned library and
reassembled exactly from the planned chunks. Every encoded FE0C frame
passed fragmented parsing and checksum checks. Maximum encoded writes
were 1,423–1,425 bytes, below the driver's 2,048-byte limit. The full
offline suite now passes 26 tests. Extraction CLI checks also verified
explicit variant selection and refusal to overwrite an existing file.

This command only reports metadata and never opens a device node.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 opengps-mtk/opengps/fw6885.py /path/to/stock/libmnl.so
```

The offline analysis used approximately 20 MiB including its Ghidra
database. No phone changes were made while the owner had the handset.

## Bring-up sequence

1. Match the identified stock MT6885 firmware variants to this phone's
   calibration and configuration. Verify link framing and the startup
   sequence. Exact image extraction and offline chunk planning now pass.
2. Implement a GPS data-link backend with bounded, cancellable reads and
   writes, reset detection and exclusive receiver ownership.
3. Obtain an acknowledged firmware start and decode receiver status.
   Verify continued Wi-Fi, Bluetooth and cellular operation.
4. Validate satellite measurements and navigation messages. Reuse the
   solver only after checking their units, timebase and layouts.
5. Test a satellite-derived fix and repeatability outdoors, then serve
   NMEA through gpsd and validate native application access.
6. Package the engine for Arch ARM64 with controlled activation and
   cleanup. Test idle power, suspend, resume and restart behavior.

Keep precise coordinates and raw location captures out of public logs
and progress messages. Start without network assistance.
