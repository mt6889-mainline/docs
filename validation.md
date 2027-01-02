# Validate a build and read its boot log

[Overview](README.md) · [Hardware evidence](hardware.md) · [Troubleshooting](troubleshooting.md)

A successful build checks the image layout. A timed boot checks the device.
Each test below describes the evidence to keep and the limits of that evidence.

## Host checks without flashing

Start in the workspace. Use the current build outputs for the profile you
want to check. Each handoff run uses the same temporary files, so run them
one at a time.

```bash
cd /mnt/kernelstuff/project-mainline
T=docs-mt6889/reno5pro
RENO_DISPLAY=v2 bash "$T/check-handoff.sh"
```

| `RENO_DISPLAY` | Expected build | Additional checks |
| --- | --- | --- |
| `lk` | `.work/kernel` | LK scanout range and display refresh node |
| `v2` | `.work/vendor` | DRM register ranges, display and codec memory routes |
| `video` | `.work/video` | Codec register ranges, LAT and CORE interrupts, and all 53 codec IOMMU ports |
| `phonewave` with `RENO_VIDEO=1` | `.work/denial/kernel-build` | Same codec checks with the radio and camera tree |
| `radios` | `.work/radio` | v2 plus radio registers, interrupts and reserved DMA memory |

[check-handoff.sh](reno5pro/check-handoff.sh) compares the standalone DTB
with the embedded board DTB. It compiles the actual kernel fixup against
libfdt on the host and feeds it the saved handset tree. On this unit the
last line reports 30 matched reservations plus memory and initrd bounds.
For the video profiles, the checker compares the split engines with the
handset's original register and interrupt lists. It also checks the Linux
IOMMU routes and port order for arbiters 4, 5, 7 and 8. The stock codec
nodes each name just one port. The checker uses the board wiring for the
full set. These checks cannot demonstrate that an interrupt has fired.

An additional case removes the panel and calibration tags and checks that
the affected devices stay disabled. The test cannot observe the live panel.

## Current board-bus validation

Use the [board-bus guide](board-buses.md) for GPIO and pin-table auditing,
read-only I²C transactions, SMI register restoration, runtime power cycles
and execution on both CMDQ engines. It documents diagnostic 304, the
production fixes and how to remove the temporary test clients from a
normal image. The older timed-ramdisk checks below remain historical
regression procedures.

## Extract one boot

LK can relay the console into the Android `expdb` partition on warm reboot.
Read it from rooted Android after [restoring and verifying Android](boot.md).
A baseline dump before the flash helps exclude stale records. Both dumps
are private and must belong to the same handset.

The following function runs on the host. It only reads the phone. Define
it in the same terminal before taking either snapshot.

```bash
cd /mnt/kernelstuff/project-mainline
T=docs-mt6889/reno5pro
umask 077
save_cph2201_expdb() {
    local serial snapshot
    serial=$(cat .work/device/serial) || return 1
    snapshot=$(mktemp .work/device/expdb.XXXXXXXX) || return 1
    adb -s "$serial" exec-out su -c 'cat /dev/block/by-name/expdb' >"$snapshot" || return 1
    test "$(stat -c %s "$snapshot")" = 20971520 || return 1
    printf '%s\n' "$snapshot"
}
```

Optionally run `before=$(save_cph2201_expdb)` **before** the test and keep
that terminal open. Once Android has been restored, run the following.
Stop on a failed read or extraction. Check that exactly one boot is present.

```bash
after=$(save_cph2201_expdb) && test -n "$after" && (
    if test -n "${before:-}"; then
        python3 "$T/extract-log.py" "$after" "$before"
    else
        python3 "$T/extract-log.py" "$after"
    fi
) >"$after.log" && grep -c 'Booting Linux on physical CPU' "$after.log"
```

Use `log="$after.log"` for the examples below. Alternatively set `log` to
an existing extracted console. The extractor looks for the 7.4.0-reno5pro
banner within the first 512 bytes of a boot record and takes consecutive
timestamped lines, up to 63,488 bytes. Missing early lines, a different
release string or a wrapped log can prevent extraction. Keep raw snapshots
local. Never combine separate boots to satisfy checks.

## Check the timed run

[check-boot.py](reno5pro/check-boot.py) consumes a single text log and
exits nonzero on a failed check. Use the flags for the image that ran.
An untimed shell lacks the timed cleanup sequence and cannot provide the
same evidence. `SKIP` means the check was omitted or the event was absent.

```bash
python3 "$T/check-boot.py" --require-arch --require-kms "$log"
```

| Additional flag | Evidence required |
| --- | --- |
| `--require-arch` | Arch Bash check and a configured high-speed gadget with a timed RAM disk |
| `--require-kms` | Active DSI scanout. The checker detects v2 from its DRM startup message. |
| `--require-cpu` | Full CPU sweeps, CCI and supply readings, governor restoration and all eight pinned workers |
| `--require-pmif` | PMIF binding, both MT6315s and GPU voltage settings |
| `--require-dram` | Nine DRAM steps with PHY readback and verified memory patterns |
| `--require-emi` | All ten CPU-driven EMI samples and the DRAM steps |
| `--require-buses` | Clock providers, AP I²C adapters, both GCE mailboxes and SMI devices on v2 with TEST_DRAM=1 |
| `--require-haptics` | AW8697 input registration and RAM playback state |
| `--require-input` | A touch press and both volume keys during the timed loop |
| `--require-s2idle` | Suspend-to-idle entry and an RTC wake after the device test |
| `--require-audio` | Progress of capture DMA and an audio rail cycle |
| `--require-sensors` | SCP startup and two reading sets for all four NanoHub channels |
| `--require-radios` | Connectivity startup, Wi-Fi readiness and Bluetooth HCI replies |
| `--require-wifi-scan` | Passive reception and successful interface cycles on the current radio profile |

### Verify PMIF, DRAM and board buses

Use the current `mainline/mt6889` kernel through `e73677652` or later.
To build the continuous-display test, run the following from the project
root. Follow [Boot and restore](boot.md) before checking a new log.

```bash
T=docs-mt6889/reno5pro
TEST_CPU=1 TEST_DRAM=1 TEST_S2IDLE=0 TEST_AUDIO=0 bash "$T/build.sh" arch-v2-test
```

For the saved result, run the complete check locally.

```bash
python3 "$T/check-boot.py" --require-arch --require-kms --require-cpu \
    --require-pmif --require-dram --require-emi --require-buses \
    --require-sensors --require-haptics out/boot-94.log
```

The host compares the PMIF and SPMI master ranges, AP channel, three
clock inputs and both MT6315 IDs against the live Android tree. The
kernel test checks PMIF binding, GPU voltage changes, CPU and SRAM
selectors and transaction errors. These readings show programmed values.
They do not measure the physical rail voltages.

The following rates came from the DDR PHY while one cluster at a time
changed frequency. The other cluster stayed at minimum.

| Cluster | Minimum | Step 4 | Step 7 | Maximum | Back at minimum |
| --- | ---: | ---: | ---: | ---: | ---: |
| A55, MT/s | 1534 | 2366 | 2366 | 3733 | 1534 |
| A77, MT/s | 1534 | 2366 | 3068 | 3733 | 1534 |

With both policies at minimum, the test requests 3733, 3068, 2366,
1866 and 1534 MT/s and then reverses the sequence. Each step checks a
16 MiB pattern. The test restores the original governor and floor. A
higher independent bandwidth vote can prevent a downshift. Investigate
any mismatch with the phone at idle. This short run does not establish
long-term memory stability or battery savings.

Release 12 includes a [runtime power utility](power.md). The separate
[CCI exercise](power.md#repeat-the-cci-check) checks the shared regulator
while a temporary CCI offset is active.

The four I²C wrapper clocks, nine active AP adapters, two GCE mailboxes,
two SMI common devices and six arbiters must match the expected addresses.
The timed test checks the haptic input device and the controller's playback
state after the 80 ms request. On boot 94 this check passed, yet the
person holding the handset felt no vibration. Record physical feedback
separately. Missing sleep or manual input events are expected for an
unattended continuous-display run.

### Verify CPU and CCI scaling

Use the kernel series through `768752ba7`. To build the boot 90 profile,
run the following from the project directory after [host setup](build.md).

```bash
TEST_CPU=1 TEST_S2IDLE=0 TEST_AUDIO=0 bash "$T/build.sh" arch-v2-test &&
    sha256sum -c out/boot-arch-v2-test.img.sha256
```

Follow [Boot and restore](boot.md) for a new run. The console should stay
visible through the countdown. The loop prints a message every five
seconds plus time spent on hardware checks. The video power checks on
boot 90 added about two seconds to one interval. To recheck the saved
result without flashing, run the checker against the text log.

```bash
python3 "$T/check-boot.py" --require-arch --require-kms --require-cpu \
    --require-sensors out/boot-90.log
```

PID 1 sets both policies to userspace at minimum frequency. It raises and
lowers one cluster at a time, then restores the original governors. Each
`CPH2201 DVFS` row contains the policy CPU, step, CPU kHz, CCI Hz, A55
processor and SRAM voltages, then A77 processor and SRAM voltages in µV.
The checker compares the 64 rows against independent sign-off values and
allows for PLL rounding. The CCI can hold the A55 supply above its own
minimum when the big cluster requests a higher interconnect frequency.

The final load check pins one short integer calculation to each CPU and
checks every result. On boots 89 and 90 the mask was 255 and the observed
peaks were 2000000 and 2600000 kHz. These short tests do not measure
sustained throughput or thermal throttling.

Boot 89 also checked scaling after resume. That profile used
`TEST_S2IDLE=1 TEST_AUDIO=1` with two planned screen blanks and a
brightness test. Recheck it separately with the following command.

```bash
python3 "$T/check-boot.py" --require-arch --require-kms --require-cpu \
    --require-s2idle --require-audio --require-sensors out/boot-89.log
```

### Watch CPU activity on Phonewave

Run [check-cpu.py](reno5pro/check-cpu.py) from a phone terminal under the
normal account. The default 75-second run reads sysfs and procfs four
times a second. It leaves governors, thermal limits and power settings
alone. A terminal opened after login can miss the startup failure. For
startup testing, start the command as soon as an authorized diagnostic
connection is available and save stdout on the host.

    python3 check-cpu.py --seconds 75

For releases 11 and 12 or a kernel with commit `28d819a54`, also check the CPU map.

    python3 check-cpu.py --check-capacity --seconds 3

The CPH2201 firmware tree assigns per-MHz weights of 284 to the A55s
and 1024 to the A77s. Linux scales them by the maximum frequency of each
policy. At 2.0 and 2.6 GHz the expected capacities are 218 for CPUs 0–3
and 1024 for CPUs 4–7. The check uses hardware maxima so thermal limits
can vary while it runs. The old tree reported 1024 for every core.

On diagnostic image 147, Telegram's render thread moved to the A77s
during scrolling with all eight CPUs allowed. Both policies remained on
`schedutil`. The kernel reported zero RCU stalls and zero oopses over
53 minutes including a Droidloom restart.

Each sample includes uptime, current frequencies, transition counters,
the hottest named CPU sensor on each cluster in millidegrees Celsius,
RCU stall and kernel oops counts, frequency limits and the eight timer
interrupt counters. The last columns follow Linux CPU numbering.
An idle CPU can stop ticking. A flat timer counter alone cannot establish
a stall. If a kernel fault counter is nonzero the program reports it and
exits unsuccessfully. A zero count only covers the observed boot so far.

After a restart, inspect the previous kernel journal locally. If the
device has restarted more than once, select the affected boot from
`journalctl --list-boots`. Avoid sharing the full journal publicly.

    sudo journalctl -b -1 -k -o short-monotonic --no-pager |
        grep -E 'rcu:|Sending NMI|responded to the NMI|NMI backtrace|watchdog:|Oops:'

Compare the kernel's own timestamps with the monitor. RCU normally
waits 21 seconds before reporting, and a backtrace request can hold up
journal delivery for another ten seconds. The first message timestamp
is later than the start of the fault.

### Check display buffer allocation on resume

Run [check-scanout.py](reno5pro/check-scanout.py) as root on the phone
with debugfs mounted. With no options it counts full-size Denial buffers
and reads free contiguous memory. On an idle test phone, use
`--allocate` to hold enough additional DRM objects for two complete sets
of nine buffers. It never takes over the display or reads pixel data.
Closing the DRM file releases the private handles even if a request fails.

Build 212 had 160 MiB of contiguous memory. After the staged core test,
the compositor repeatedly failed to allocate 2,573 contiguous pages at a
time. On build 213 with 256 MiB, nine existing buffers and nine temporary
ones fit together with 56,944 KiB free. Check the kernel journal after a
sleep cycle for allocation errors and confirm that the lock screen responds.
A successful allocation alone cannot verify the visible screen.

### Check Wi-Fi notifications during Android startup

Use a kernel containing `07f0c69ad` or its equivalent. On the phone, with
Gen4m active, run [check-wlan-notifier.sh](reno5pro/check-wlan-notifier.sh)
as root. It creates a private network namespace and makes no changes to
the host or Android interfaces. It needs Bash, util-linux and iproute2.

    sudo bash check-wlan-notifier.sh

Expect 64 IPv4 add/remove cycles on each virtual interface and zero RCU
stalls or oopses. The script checks the counters before and after the
cycles. Continue the CPU monitor for at least one stall interval and
check the subsequent kernel journal. Also reboot with Wi-Fi and Droidloom
enabled. Check that the host Wi-Fi link is up, Android acquires an IPv4
address on its own `wlan0` and both CPU policies still use schedutil.

The diagnostic kernel for image 143 used `CONFIG_ARM64_PSEUDO_NMI=y` and
`irqchip.gicv3_pseudo_nmi=1`. Its boot log confirmed that GICv3 pseudo-NMIs
were enabled. This let the backtrace reach CPU 6 while normal interrupts
were masked. The release kernel uses the usual interrupt configuration.

### Reproduce the radio result

On this workspace, the following command rechecks the saved boot 86 log.
For another run replace the path with its extracted log. The image used
`TEST_AUDIO=1` and `TEST_S2IDLE=1`.

```bash
python3 "$T/check-boot.py" --require-arch --require-kms \
    --require-s2idle --require-audio --require-sensors \
    --require-radios --require-wifi-scan out/boot-86.log
```

Boot 86 yields 108 passes, three skipped manual inputs and zero failures.
The station cycled up and down three times, toggled power saving and
received beacons on both bands. The middle scan overlapped the Bluetooth
check. This procedure never joins a network or pairs a device.

### Check JPEG and H.264 separately

Use the [hardware video procedure](video.md) to test the individual engines.
A successful boot, a list of supported formats or smooth playback alone
cannot establish which video engine processed the frames.

| Build | Observation | What it establishes |
| --- | --- | --- |
| 77 | Both H.264 opens returned `-EIO`. JPEG completed two round trips. | Historical failure during service setup. Later builds opened these sessions. |
| 153 | VCU DMA checks and two JPEG round trips passed. H.264, HEVC and VP9 headers parsed. | The service can read 320 × 256 sequence information. The first VENC0 frame still stalled. |
| 154 | H.264 produced complete keyframes after loading the rate-control firmware. | A software decoder recovered the input patterns. |
| 156 | Each codec produced 2 smoke-test pictures, 300 in one run and 64 while a second client used the other codec. | All 732 frames matched. VENC0 returned to runtime suspend. |
| Host checks for 157 | Five cycles exercised all three decoder headers and both encoder job inspections. | Buffer validation and service integration only. No hardware decode result. |

Keep the H.264 and HEVC streams separate. Check frame count, picture type,
size, luma and chroma in an independent decoder. Hardware **decoding**
requires its own output buffers and comparison with a software reference.

## Observations during a boot

| Phase | Expected on the phone or in the log |
| --- | --- |
| Before USB | Kernel console, framebuffer check, Bash self-test and RTC check. The v2 sleep profile can blank twice here. |
| USB ready | ACM appears. Tap the panel and press each volume key once. A v2 build with sleep enabled then tests brightness 400 and 640. |
| Early and middle of countdown | Driver bindings, CPU policies, GPU jobs and profile-specific probes. The sensor helper runs twice. |
| After roughly 31 seconds of loop time | Post-cleanup power, GPU and storage checks. v2 cycles the video engines three times. Optional audio checks run here. |
| End | PID 1 requests the bootloader. The last expected kernel message includes `Restarting system with command 'bootloader'`. |

On an Arch console the following commands only read state. Run `sensors`
on v2 profiles when present. For a standardized timed run let the automatic
sensor checks finish without adding manual samples.

```bash
cat /sys/devices/system/cpu/online
cat /sys/power/mem_sleep
cat /sys/class/backlight/ana6705/actual_brightness
cat /sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq
cat /sys/class/power_supply/*/status
if command -v sensors >/dev/null; then sensors; fi
```

## Record a result

Keep a private record of both Git revisions, target, build flags, image
hash, boot identifier, pass/fail/skip counts, observed panel and input
behavior, first unexpected event, and the post-restore hash comparison.
Separate manual observations from kernel messages. Only publish redacted
excerpts. Keep serials, radio addresses, factory data, keys, partition
dumps and generated images out of Git.
