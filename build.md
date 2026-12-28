# Build a Reno5 Pro boot image

[Overview](README.md) · [Boot and restore](boot.md) · [Validation](validation.md)

**Installed Denial Mobile** — follow the [Phonewave guide](phonewave.md).
The timed test and Android restore instructions assume intact Android userdata.

For a first test, choose **arch-v2-test**. It gives you a DRM console,
USB Bash and a timed return to LK without a planned screen blank or dim.
The build writes local files. The [boot procedure](boot.md) changes the phone.

## Arch Linux host

Use a normal user. Start each terminal in the project directory. The tools
also work through the project-level `reno5pro` symlink.

```bash
cd /mnt/kernelstuff/project-mainline
T=docs-mt6889/reno5pro
source "$T/env.sh"
git -C linux-7.4 status --short --branch
git -C docs-mt6889 status --short --branch
df -h .
```

| Input | Purpose |
| --- | --- |
| `linux-7.4/` on `mainline/mt6889` at `e73677652` or later | Kernel, board descriptions and configurations |
| `docs-mt6889/` on `mt6889/docs` | Host tools, initramfs sources, tests and guides |
| `clang/bin/` | LLVM tools for arm64 and static PID 1 |
| `boot.img` | Exact v2 packaging template checked by [pack.py](reno5pro/pack.py) |
| `AIK/AIK-Linux/split_img/boot.img-dtb` | Original device tree table for LK |
| `.work/device/live.dtb` | Saved Android device tree for handoff checks |
| `.work/device/original-boot.img` | Installed boot partition for restoration |

The stock template and installed boot partition differ on the test phone.
Keep both. Never substitute the template for the backup.

Use the kernel build dependencies including a host compiler, GNU binutils,
OpenSSL and ELF development headers. Check the commands and local inputs
below. ADB and fastboot are needed for device work. The console examples
use picocom. The scripts use `.work/tmp` and `.work/cache` for local scratch
and cache files.

```bash
for cmd in git make cc ld readelf flex bison bc python3 cpio gzip openssl \
           avbtool sha256sum bsdtar curl gpg gpgv adb fastboot picocom; do
    command -v "$cmd" >/dev/null || echo "Missing host command $cmd"
done
for file in clang/bin/clang clang/bin/ld.lld clang/bin/llvm-objcopy \
            boot.img AIK/AIK-Linux/split_img/boot.img-dtb; do
    test -s "$file" || echo "Missing input $file"
done
```

Arch builds fetch missing packages and signatures into `.work/arch/pkgs/`.
[arch-root.py](reno5pro/arch-root.py) checks [pinned hashes](reno5pro/arch-root.sha256),
the signing fingerprint and AArch64 ELF dependencies before installing a
small subset of Bash, coreutils, dmesg, mtools and libraries.

## Save the handset state once

On an **existing workspace**, check the saved files and skip collection
of any items already present.

```bash
sha256sum -c .work/device/original-boot.sha256
test -s .work/device/live.dtb && test -s .work/device/serial
```

On a **new workspace only**, connect the unlocked CPH2201 running rooted
Android. Authorize USB debugging and root for the ADB shell. Check that
only this device is attached, its model is `CPH2201` and `su` returns uid 0.

```bash
adb devices
adb shell getprop ro.product.model
adb shell su -c id
```

Run `bash "$T/backup.sh"` once. It refuses an existing `.work/device`.
It reads the full 32 MiB boot partition, compares the hash with a second
read on the phone and checks the live FDT header and MT6885 compatibility.
Keep a separate private copy of the backup, checksum, live tree and serial.
Investigate a mismatch after an Android update before any further flashing.

## Choose one target

| Target | Build directory | Userspace and features | Return to LK |
| --- | --- | --- | --- |
| `arch-v2-test` | `.work/vendor` | Arch, downstream DRM v2 and NanoHub | Timed |
| `arch-radios-test` | `.work/radio` | v2 plus Wi-Fi and Bluetooth | Timed |
| `arch-video-test` | `.work/video` | v2 plus JPEG, VCU and the handset video service | Timed |
| `arch-test` | `.work/kernel` | Arch and fixed-mode LK display | Timed |
| `arch-shell` | `.work/kernel` | Arch and writable RAM disk mode | Bash exit |
| `test` | `.work/kernel` | Handset Bash, uname and dmesg with Android libraries | Timed |
| `shell` | `.work/kernel` | Same handset tools, interactive session | Bash exit |

All seven targets start via LK. The radio and video targets extend v2
independently. Both shell variants use the fixed-mode display driver.

For a Phonewave build with both radios and video diagnostics, prefix the
usual `phonewave.sh` invocation with `RENO_VIDEO=1`. This adds the codec
nodes, VCU diagnostics and VENC0. The boot image includes two private
rate-control firmware files from the verified handset cache. Only the
session probes require a separately staged ARM32 service. The normal
release build omits these diagnostics. See [Hardware video](video.md)
for the staging and stream checks.

## Collect profile-specific inputs

Run only the applicable commands on the host with the original rooted
Android system running. Keep all handset files and resulting images private.

| Profile | One-time command | Contents |
| --- | --- | --- |
| v2 variants, optional | `bash "$T/sensor-calibration.sh"` | 28 bytes of light, accelerometer and gyro offsets plus a serial check. The hub can use defaults. |
| `arch-radios-test` | `python3 "$T/radio-firmware.py" collect` | Firmware, board settings, WLAN calibration and the controller address in `.work/device/radio-firmware/` |
| `arch-video-test` or Phonewave with `RENO_VIDEO=1` | `python3 "$T/vcu-tools.py" collect` | Android's running `vpud`, ARM32 linker and libraries in `.work/device/vpud-runtime/`. The encoder firmware comes from the cached `libvcodecdrv.so`. |
| `test` and `shell` | `python3 "$T/phone-tools.py"` | Termux commands, AArch64 linker and libraries in `.work/phone-tools/`. The build also runs this helper and uses the host vt100 terminfo entry. |

Check the selected cache with `(cd .work/device/radio-firmware && sha256sum -c SHA256SUMS)`
or the equivalent in `vpud-runtime`. The radio image also includes the
signed regulatory database. Keep calibration tied to the original handset.

## Build and verify

Run one build at a time. Profiles share handoff and verification files.
Set `JOBS` to adjust parallelism. The default is eight.

```bash
cd /mnt/kernelstuff/project-mainline
T=docs-mt6889/reno5pro
target=arch-v2-test
JOBS=6 TEST_S2IDLE=0 TEST_AUDIO=0 bash "$T/build.sh" "$target" &&
    sha256sum -c "out/boot-$target.img.sha256"
```

A successful build verifies the selected configuration and embedded DTB,
checks the LK handoff, builds the initramfs and verifies the AVB footer
and payload hash. The first build generates `.work/reno5pro-development.pem`
if absent. This is a private development key for an unlocked handset.

| Output | Contents |
| --- | --- |
| `out/boot-<target>.img` | Signed boot image, 33,554,432 bytes |
| `out/boot-<target>.img.sha256` | Checksum relative to the project root |
| `out/initramfs-<target>.cpio.gz` | Compressed RAM filesystem |
| Build directory | Generated `.config`, `arch/arm64/boot/Image`, DTBs and headers |

Rebuilding replaces the same target's files. A failed build can leave an
older image in place. Record the build flags, hash and both Git revisions.
Only proceed after a successful build and checksum check.

### Optional AW8697 waveform

For the haptic test, copy the waveform from this CPH2201 while Android
is running. The Arch ramdisk builder verifies the local file against its
known digest. Keep the file outside Git. The input driver needs this file
at probe time. Without it, omit `--require-haptics` and expect no pulse.

```bash
adb -s "$(cat .work/device/serial)" pull /odm/firmware/aw8697_haptic_235.bin .work/device/
```

### Timed checks

- `TEST_CPU=1` sweeps both CPU clusters in both directions and runs a
  short pinned workload on all eight cores. Default timed builds sample
  four steps per cluster to conserve console log space. Use the
  [CPU validation procedure](validation.md#verify-cpu-and-cci-scaling).
- `TEST_DRAM=1` checks the five trained rates used by Linux, takes DDR
  PHY readings during CPU transitions and verifies 16 MiB of memory at
  each floor. It also logs the clock and I²C controller addresses. Pair it with `TEST_CPU=1` for the full EMI check.
- `TEST_S2IDLE=1` requests a device suspend test followed by RTC wake from
  suspend-to-idle. On v2 expect two planned blanks and a brightness test.
  By default, both timed display profiles skip blanking and dimming.
- `TEST_AUDIO=1` checks capture DMA progress and rail switching. It saves
  no recording. Use the [Phonewave audio check](phonewave.md#check-the-speaker-and-microphone)
  for microphone signal and speaker output on the installed system.
- Shell targets skip timed sleep tests. The paused deep-sleep changes are
  outside the clean branch.

To reproduce the profile used for boot 86 after collecting radio inputs,
run this build instead of the default one.

```bash
target=arch-radios-test
TEST_S2IDLE=1 TEST_AUDIO=1 bash "$T/build.sh" "$target" &&
    sha256sum -c "out/boot-$target.img.sha256"
```

Read [Boot and restore](boot.md) before using the image. For host-only
checks, see [Validation](validation.md).
