# Troubleshooting the CPH2201 port

[Overview](README.md) · [Restore Android](boot.md#5-restore-the-installed-android-boot-image) · [Read logs](validation.md)

**Installed Denial Mobile** — follow the [Phonewave guide](phonewave.md).
The timed test and Android restore instructions assume intact Android userdata.

**If the phone is already in fastboot with a test image installed**, use
[the restore procedure](boot.md#5-restore-the-installed-android-boot-image).
Rebooting alone runs the same installed image again. Keep recovery free
of test images. Stop if the product, serial or backup does not match.

## Identify the last successful step

| Symptom | Check first | Next step |
| --- | --- | --- |
| Existing backup directory | Inspect the saved checksum, serial and live tree. | Reuse a verified snapshot for the same handset. Preserve incomplete or mismatched files for investigation. |
| Package fetch or signature error | Check the exact archive, signature and hash in [the package list](reno5pro/arch-root.sha256). | Restore the matching cached package or obtain the pinned signed package. Leave verification enabled. |
| Missing radio or video files | Confirm the target, cache manifest and matching handset. | Collect the [profile inputs](build.md#collect-profile-specific-inputs) from rooted Android. For video, check that `vpud` is running. |
| Handoff assertion or DTB mismatch | Compare `RENO_DISPLAY`, the generated configuration and embedded board DTB. | Rebuild the chosen target and repeat the matching [host check](validation.md#host-checks-without-flashing). Do not flash a failed build. |
| Image packer rejects layout | Check the template hash, AIK DT table, ramdisk size and load boundaries. | Use the original matching template and keep the image within the 32 MiB partition. Preserve all size checks. |
| ADB disappears after flashing | Determine whether LK fastboot or USB ACM is present. | Use `watch.py` for Linux and `fastboot devices` for LK. ADB becomes available again in Android. |
| Only the OPPO splash or a black screen | Look for ACM and the return to LK. A working serial console distinguishes a display failure from an early stall. | Let an attended timed boot finish. If it stalls, use the handset's hardware controls to enter fastboot and restore the backup. |
| USB gadget appears but Bash does not | Check the port from `watch.py`, permissions and whether another program holds the port. | Open that port with picocom and press Enter. Save observations before the countdown expires. |
| Serial works but no USB disk | Check for `USB RAM disk unavailable, keeping ACM` and confirm an Arch target. | The handset-tool profiles have no FAT helper. On Arch inspect the RAM disk and gadget messages. |
| Restore reports a mismatch | Compare product, original checksum, saved serial and current device state. | Stop before another write. Do not replace the original image or edit the checksum to make a test pass. |
| No new console found | Check the full 20 MiB length, previous snapshot, release string and whether the phone made a warm restart. | Keep the raw snapshots. A wrapped or truncated log may be unusable. Inspect serial output from the same run if available. |

## Display and power

**Planned blanks.** Only builds with `TEST_S2IDLE=1` exercise device
suspend, resume, then RTC wake from suspend-to-idle. The later 400 to 640
brightness check should leave the console readable. On a default timed
build, `CPH2201 continuous display test` marks a run without deliberate
blanking. Repeated blackouts during that run need investigation. Record
when they occur relative to USB readiness and the video power checks.

**Several display checks fail together.** The checker selects the v2
rules when it finds `mediatek-drm-v2 14116000.display: DRM clients ready`.
If the marker is missing, check the selected build and completeness of the
log first. The fixed-mode driver uses `mtk_cmdq` and `mtk-smi-larb`. The v2
path uses `mtk_cmdq_mbox` and `mtk-smi-larb-legacy`. A failure in the former
checks can follow a missing v2 startup line. Investigate the first probe
failure, then panel binding, frame completion, TE cadence and vblank.

**Regulator messages.** A regulator switching off after its last consumer
releases it can be expected. Compare its later state with the consumer's
workload. For example, the capture test checks that VAUD18 turns on and
returns to idle. The message `Not disabling unused regulators` indicates
that unused regulator cleanup was skipped on that run. Check the kernel
command line and the post-cleanup evidence before drawing conclusions.

**Repeated power-controller errors.** Record the first domain, failing
protection step and timeout phase. Review MDP bus clocks and the isolation
bits shared with other powered-down domains. Compare the state before and
after the three codec power cycles. A permanent power vote would hide the
idle transition that needs verification.

## Wi-Fi shows as disconnected in Settings

The Reno exposes two stations on one radio. Settings reads the first
wireless interface and lists access points from both. An active connection
on the other interface can appear in Quick Settings alone. Joining can also
fail when the access point belongs to a different station.

The Reno's Phonewave boot tail installs
`/run/NetworkManager/conf.d/80-cph2201-wifi.conf` before NetworkManager
starts. Run `nmcli -f DEVICE,STATE device` to check that wlan0 is connected
and wlan1 is unmanaged. The USB gadget keeps its existing policy. Check
`NetworkManager --print-config` if another file overrides the list.

The boot config leaves saved profiles alone. To move an old profile pinned
to wlan1, select its UUID locally in `nmcli connection show`. Set `uuid` to
that value. These commands briefly interrupt Wi-Fi, so use a local terminal
or a USB console.

```sh
sudo nmcli connection modify uuid "$uuid" connection.interface-name wlan0
sudo nmcli connection up uuid "$uuid" ifname wlan0
nmcli device wifi rescan ifname wlan0
```

## WPA3 gets stuck on Connecting

If Settings lists the correct access point but a repeat join stalls, check
the supplicant journal for `No PMK set for PTK derivation`. On the affected
kernel, Gen4m could reuse a cached identifier after the supplicant had
discarded the corresponding entry. The access point accepted association
but the connection failed before address assignment.

Kernel commit `a907c6b60` clears that station's cache on local SAE
disconnect. The Phonewave single-station setting handles which interface
Settings displays. Neither change requires a dispatcher hook or a change
to the network's security settings.

To repeat the check from a USB console, set `uuid` to the currently
connected WPA3 profile. These commands briefly interrupt Wi-Fi.

```sh
sudo nmcli device disconnect wlan0
sleep 1.5
sudo nmcli --wait 10 connection up uuid "$uuid" ifname wlan0
sudo wpa_cli -i wlan0 status | grep -E '^(wpa_state|key_mgmt|pmf)='
```

Expect `COMPLETED`, `SAE` and `pmf=1`. Boot 209 passed four joins with
pauses of 1.5, 0, 0.25 and 1.5 seconds. Each join recorded a new PMKSA
entry before connecting. A radio toggle, a switch to a different network
and two scan refreshes also completed.

## Peripherals

- **Wi-Fi** — Check Conninfra binding, calibration, DMA allocation,
  regulatory database and firmware reset messages before evaluating scan
  results. No DHCP lease is expected from the passive test.
- **Bluetooth** — An HCI version response verifies local communication.
  Pairing and audio require separate user-space tests.
- **Video** — Check VCU DMA before starting the service. Check VENC0
  firmware separately if the first frame fails. A missing or mismatched
  rate-control file prevents encoding. [Run the codec checks](video.md)
  to isolate JPEG, encoder output and decoder header parsing.
- **Sensors** — Look for `mt6885-nanohub` among the IIO device names.
  An MT6360 ADC is a different device. Review the [units and calibration](Documentation/iio/mt6885-nanohub.rst)
  before interpreting magnetic field or illumination values.
- **Vibration** — Check for the AW8697 input device and RAM playback state
  0x7. If probe fails, check the waveform file, pull-ups on pins 120 and
  121, the common timing registers and AP channel selection on I²C9.
  Boot 94 reported playback, but the person holding the phone felt no pulse.

For an issue report, include the target, kernel and tools commits, build
flags, first failing message, recovery outcome and a short redacted log.
Never attach the complete expdb dump or handset calibration.
