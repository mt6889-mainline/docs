# Boot Linux and restore Android

[Overview](README.md) · [Build profiles](build.md) · [Logs and checks](validation.md)

**Installed Denial Mobile** — follow the [Phonewave guide](phonewave.md).
The timed test and Android restore instructions assume intact Android userdata.

**Read the restore steps before flashing.** Linux runs from RAM, but the
image stays on the boot partition across resets. The countdown returns
to LK fastboot. You must restore the saved Android boot image separately.

Use only the unlocked CPH2201, a trusted host and a stable USB data cable.
The gadget exposes an unauthenticated root shell. Keep tests short and
attended while charging and thermal control are incomplete. Stop if the
handset becomes unusually warm. Keep a working way to enter fastboot with
the hardware buttons. A hard lockup can also stop the restart timers.

## 1. Check the image and backup

Start with the original Android system running. In host terminal A, select
the exact target you just [built](build.md). This example uses DRM v2.

```bash
cd /mnt/kernelstuff/project-mainline
T=docs-mt6889/reno5pro
target=arch-v2-test
adb devices
sha256sum -c .work/device/original-boot.sha256
sha256sum -c "out/boot-$target.img.sha256"
```

Stop if either check fails. Confirm the handset is the only authorized
Android device. To distinguish an old log from a new one, optionally save
an [expdb snapshot](validation.md#extract-one-boot) before flashing.

## 2. Watch for USB

In host terminal B, start the watcher immediately before the test.
It reads sysfs without opening the serial port.

```bash
cd /mnt/kernelstuff/project-mainline
python3 docs-mt6889/reno5pro/watch.py 90
```

The watcher initially reports an absent gadget. Android ADB disappears
when the phone reboots. The Linux console uses USB ACM, without ADB.

## 3. Flash the boot partition

In terminal A, the following command **writes the boot partition**.

```bash
bash "$T/test.sh" "$target"
```

[test.sh](reno5pro/test.sh) checks the serial, model, saved and live boot
hashes, and test image digest. It reboots to LK, checks product
`k6889v1_64_k419`, unlock state and the 32 MiB partition, then flashes
`boot` and reboots. If a check fails, determine whether the handset is still
in Android or already in fastboot before doing anything else.

This handset cannot use `fastboot boot`. Leave recovery untouched during
Linux tests. If a separate recovery operation is ever necessary, the
handset requires a fresh `fastboot flash recovery recovery.img` before
entering recovery. Never put a Linux test image in that slot.

## 4. Use the console

The phone should show the console and, on Arch, **USB Bash ready**.
The watcher looks for USB ID `0525:a4a7` and a matching `ttyACM` port.
Once it prints the port, stop just the watcher with Ctrl+C and start
picocom. Substitute the actual port on your host.

```bash
sudo picocom -b 115200 /dev/ttyACM0
```

Press Enter. Run these commands at the phone's `reno5pro#` prompt.

```bash
uname -a
dmesg
```

Expect `7.4.0-reno5pro` and eight online CPUs. The display shows messages
and the countdown. Bash receives input through USB serial. There is no
persistent Arch installation, desktop, mounted Android filesystem or
configured network in this initramfs.

- **Timed build** — Tap the screen and press each volume key once after
  USB is ready. Let the run finish to capture the late power checks.
  PID 1 counts about 45 seconds after USB setup. Synchronous tests can
  extend the wall time. The v2 profiles also arm an independent 75-second
  emergency restart early in boot when the reboot register check succeeds.
- **Untimed shell** — Use `arch-shell` or `shell` only after confirming ACM
  access on a timed build. Type `exit` in Bash to request fastboot.
  Closing the host terminal alone is unreliable. A failed USB setup also
  sends PID 1 back to LK if it can still run.

## 5. Restore the installed Android boot image

If already in fastboot after a stall, start here. Reinitialize the host
variables even in a new terminal. Check the reported fastboot serial
against the saved one locally. Keep it private.

```bash
cd /mnt/kernelstuff/project-mainline
T=docs-mt6889/reno5pro
serial=$(cat .work/device/serial)
fastboot -s "$serial" devices
sha256sum -c .work/device/original-boot.sha256
```

Once you have confirmed the correct handset and backup, run the restore.
It checks the backup, product and partition size, flashes the saved
`.work/device/original-boot.img` to `boot` and requests a reboot.

```bash
bash "$T/restore.sh"
```

After Android starts, verify the contents on the handset. A successful
fastboot write alone does not establish that Android has started.

```bash
adb -s "$serial" wait-for-device
adb -s "$serial" shell getprop sys.boot_completed
adb -s "$serial" shell su -c 'sha256sum /dev/block/by-name/boot'
cat .work/device/original-boot.sha256
```

Wait for `sys.boot_completed` to return `1`. The two 64-character hashes
must match. The file names differ. If the phone stays in fastboot or
verification fails, keep the backup intact and follow the
[troubleshooting guide](troubleshooting.md). Once verified, [collect the log](validation.md#extract-one-boot).

## Optional RAM disk transfer

Arch images export a removable 64 MiB FAT image named `RENO5PRO` alongside
ACM. Open `UNAME.TXT` on the host to check read access. The disk exists
only in RAM. Timed images export it read-only. Writable transfer on
`arch-shell` still needs end-to-end hardware validation.

For an untimed session, eject the disk on the host while leaving the USB
cable connected. Run these commands in the phone's Bash shell.

```bash
transfer list
transfer get UNAME.TXT
uname -a > /run/version.txt
transfer put /run/version.txt
transfer attach
```

`get` copies a file into `/run/`. `put` copies a local file onto the FAT
image. The helper refuses local access while the host owns the disk.
Copy anything needed to the host and eject it again before exiting Bash.
Rebooting loses the entire RAM disk.
