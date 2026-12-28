# Denial Mobile on the Reno5 Pro 5G

[Overview](README.md) · [Hardware](hardware.md)

This handset runs the December 20, 2026 Arch Linux ARM image from
userdata. The bootloader, recovery and partition layout stay in place.
The 32 MiB boot partition contains the Linux 7.4 kernel, Phonewave
ramdisk, original DT table and device-specific EROFS filesystem. LK reads
the v2 boot header. No separate init_boot partition exists. The phone
mounts an ext4 root of about 220 GiB and EROFS at /usr/lib/modules.

Release 12 (`out/boot-cph2201-12.img`) adds [DRAM speed and voltage
controls](power.md), shorter CPU and CCI clock transitions, charger input
readings and faster thermal polling. It starts with automatic DRAM scaling,
zero trims and VCORE floor 3. Its kernel matches diagnostic build 169 byte
for byte. The release ramdisk files and modes match release 11. The boot
image and power tool were verified before flashing only the boot partition.
USB networking returned on the installed release.

Release 11 introduced the Gen4m fix for
[Droidloom startup stalls](hardware.md#interpreting-power-results) and the
[CPU capacity map](validation.md#watch-cpu-activity-on-phonewave) in
`28d819a54`. Its kernel matches diagnostic image 147 byte for byte.
It starts Denial locked and retries
radio setup when the modem is still starting. It retains the tuned bottom
speaker, main microphone, corrected 60 and 90 Hz timings and Droidloom support.
The first display configuration uses scale 2. Existing user settings can
override the preferred 60 Hz mode.

## Rebuild and update boot

Keep the phonewave, linux-7.4 and docs-mt6889 checkouts together. The
host needs the [kernel build tools](build.md), erofs-utils, lz4, cpio,
unpack_bootimg, avbtool, Cargo and a Rust aarch64-unknown-linux-gnu target.
Install the Arch `lv2` package on the build host for `lv2/core/lv2.h`.
The packer builds the speaker plugin against the ARM64 sysroot.
Retain the per-device firmware, calibration and original boot template.
The image contains private radio data.

From the project root, choose an unused image name. The wrapper builds
in .work/denial/kernel-build, separate from the timed console images.

    bash reno5pro/phonewave.sh cph2201-next /mnt/kernelstuff/denial-mobile-2026.12.20
    sha256sum -c out/boot-cph2201-next.img.sha256

With only this handset in LK fastboot, verify the expected product
k6889v1_64_k419 and boot size 2000000 in hexadecimal. Then update boot.

    fastboot getvar product
    fastboot getvar partition-size:boot
    fastboot flash boot out/boot-cph2201-next.img
    fastboot reboot

**Never repeat the userdata install for a kernel update.** It erases
accounts, settings and files. The initial install procedure is in
phonewave/devices/cph2201/README.md. To roll back a kernel update,
flash a previously verified Phonewave boot image. The local
`out/boot-cph2201-7.img` predates the startup lock and radio retry fixes.
Flashing the Android boot image alone cannot recover erased Android data.

## Check the running session

In the phone terminal, run the following under the normal account.

    uname -r
    systemctl --failed
    systemctl --user --failed
    ps -C deniald -o uid,comm
    denialctl outputs
    findmnt /
    findmnt /usr/lib/modules
    grep Cma /proc/meminfo
    journalctl -b --grep='Mali-G77|submitted fresh KMS frame|failed to allocate'

The saved account runs Denial as UID 1000 on this installation. The
compositor should never run as root. A reset during first setup left a
zero-length user.conf once. The device drop-in now skips startup if that
file is empty. The Phonewave source also writes new account files
atomically. The original release on disk predates that installer change.
On a configured phone, systemd starts `denial-session --start-locked`.
Boot 139 showed the lock screen before the launcher. This uses the
existing authentication settings. Verify the PIN and storage encryption
separately before storing private data.

The original Mesa build lacks a G77 entry. The boot tail prepares two
version-checked RAM copies for Denial. The [G77 package set](mesa-g77/README.md)
includes a source-level model entry and a Valhall v9 PanVK backend. Check the
new drivers on the phone before installation. A different package hash skips
this compatibility step on the next boot.

The kernel includes Rust Binder, private networking for the Android
container and Panfrost timeline synchronization. The bridge uses the
host's Mesa drivers. The [Droidloom package](mesa-g77/android/README.md)
provides Android's own Panfrost and PanVK libraries, including the Vulkan
HAL. Without this package the original boot service prepares a hash-checked
Android Gallium copy. To check startup under your normal account,
run the following and open Android Settings.

    systemctl is-active mesa-g77-droidloom.service
    droidloomctl status

On release 11 the owner confirmed Android apps opened after a reboot.
If the runtime is stopped, run `droidloomctl start` and `droidloomctl wait`
from a terminal in the normal Denial session. See the [Android driver
checks](mesa-g77/android/README.md) for media playback and frame timing.

The USB network gives the phone 10.77.71.2 and the computer 10.77.71.1.
A working USB link alone does not provide internet. The release boot
image contains no test SSH key. Keep the device connected to a trusted
computer during maintenance.

## Diagnose a pause before Android apps connect

In an authorized Android shell, check the active network and resolver.

    dumpsys connectivity | grep '^  NetworkAgentInfo'
    dumpsys dnsresolver | grep -E 'doh_query_timeout_ms|score\{|:443 url'
    device_config get netd_native doh_query_timeout_ms
    settings get global private_dns_mode

On this installation, Android used automatic Private DNS. The encrypted
resolver timed out on 16 of 128 samples while the router answered all 21
of its samples. The Android resolver's default HTTPS DNS query timeout
was 30 seconds. The following per-installation change shortened that wait
to 1.5 seconds. It leaves the user's Private DNS mode and servers intact.
In automatic mode, Android can fall back to the network's regular DNS
sooner. This setting affects all apps inside this Android installation.

    device_config put netd_native doh_query_timeout_ms 1500

The original flag was unset on this handset. To restore that state, run
the following in the same Android shell. If a different installation has
an existing value, record and restore that value instead.

    device_config delete netd_native doh_query_timeout_ms

Save open work, restart Droidloom and verify the **active** value with
`dumpsys dnsresolver`. The resolver initially kept its cached value even
after `device_config get` reported 1500. The new limit persisted across a
phone reboot. With the HTTPS resolver timing out and the router still
answering, all 24 uncached test queries succeeded in 1.50–1.78 seconds.

The limit applies to individual HTTPS DNS queries. Other DNS retries and
connection attempts can take longer. During a separate outage the router
answered pings but both the wired PC and the phone timed out on the same
HTTPS destinations. Check another device on the same network before
changing Android settings. After connectivity returned, Android validated
the network again and 16 fresh lookups all completed within 599 ms.

## Check cellular registration

The MD6297 can open its AT port before it accepts the command to power up
the radio. On boot 136, the first command failed at 9.2 seconds. The
retry succeeded at 10.7 seconds, the SIM became ready at 11.8 seconds
and the phone registered on 4G by 17 seconds. The service now checks
radio power before probing the SIM and keeps the five-second registration
poll on schedule even when unrelated modem events arrive.

Check registration without placing a call or starting a data connection.

    systemctl is-active cph2201-modem dmail
    busctl get-property org.dmail /org/dmail org.dmail.Modem1 RadioPowered
    busctl get-property org.dmail /org/dmail org.dmail.Modem1 State
    busctl get-property org.dmail /org/dmail org.dmail.Modem1 Technology
    busctl get-property org.dmail /org/dmail org.dmail.Data1 Enabled

Boots 138–140 reported `registered` and `4g` by 17 seconds with data off.
Registration times depend on the network. These checks cover startup only.
The owner separately confirmed 5G, mobile data, voice calls and SMS during
normal use. The call transport is unconfirmed, so VoLTE remains unverified.

## Check the speaker and microphone

The CPH2201 boot image carries a HiFi profile for the bottom speaker and
the main microphone. At boot, `cph2201-audio.service` combines it with the
installed ALSA configuration in `/run/cph2201-ucm2`. WirePlumber and PipeWire
use that directory. The system package files stay unchanged.

WirePlumber applies the music profile only to the built-in HiFi speaker.
It filters bass below 180 Hz and reduces two upper-midrange peaks at
4050 Hz and 4720 Hz. PipeWire then adds up to 1.5 dB on quieter passages
and limits sample peaks to 94% of full scale. The limiter holds a gain
reduction for 10 ms and has a 100 ms release time constant. The amp runs
without boost. This setup lacks the factory DSP's thermal and excursion
feedback. Direct ALSA playback bypasses the software filters.

Run these commands in the phone terminal under your normal account.

    systemctl is-active cph2201-audio.service
    systemctl --user is-active wireplumber pipewire pipewire-pulse
    wpctl status
    pactl get-default-sink
    pactl get-default-source
    ALSA_CONFIG_UCM2=/run/cph2201-ucm2 alsaucm -c hw:mt6885mt6359 list _verbs

Expect `HiFi`, a sink ending in `__Speaker__sink` and a source ending in
`__Mic__source`. A lone Dummy Output indicates a missing route. Inspect
`journalctl -b -u cph2201-audio.service` and
`journalctl --user -b -u wireplumber` before changing mixer controls.

During playback, confirm that PipeWire has loaded the limiter from the
running kernel's boot image. Run this as the desktop user.

    pid=$(systemctl --user show -p MainPID --value pipewire.service)
    grep -F "/usr/lib/modules/$(uname -r)/lv2/cph2201.lv2/speaker.so" "/proc/$pid/maps"

If the plugin is missing, check `journalctl --user -b -u pipewire` for
filter errors. The ALSA adapter on this image accepts at most 511 bytes
per serialized graph. A longer graph can leave the speaker playing
without the EQ or limiter.

For a signal test, copy [check-audio.py](reno5pro/check-audio.py) to the
phone, close other audio apps and keep the bottom openings clear. Set
speaker volume to 60–85% and unmute the mic. Hold the phone at arm’s
length in a quiet room. Run the following in the script's directory.

    python3 check-audio.py --play

The check plays two brief tones, one on each stereo channel. It meters
the physical microphone for four seconds in memory and prints only the
level above background at each test frequency. Both should exceed 10 dB.
This is a signal check. It does not measure loudness or voice quality.
Restore your preferred volume afterward.

On boot 132 the profile loaded automatically after reboot. At 72% media
volume the mic measured the 988 Hz and 1480 Hz tones at 27.0 and 32.6 dB
above background in their respective bins. PipeWire accepted 44.1 kHz
stereo playback and 16 kHz mono capture together. Both hardware streams
ran at 48 kHz and closed after idle. Boot 130 also verified input mute.
The amplifier returned to power-down after playback on boot 129. Call
audio and the earpiece have separate routing requirements.

## Check the cameras

Open Camera to check the main, 0.6× and selfie views. Close the app before
starting a command-line session. See the [five-camera guide](camera.md)
for the matching Braun tools, the two auxiliary modules and the measured
preview rates. A kernel update also updates Braun and its sensor profiles
on this installation.

## Pacman download sandbox

The December image runs pacman downloads as alpm. If a refresh reports
both missing Landlock support and a failure switching to alpm, check the
running kernel before changing the account. The downloader sets up its
filesystem sandbox before it changes user. The second message can refer
to the same setup failure.

    sudo cat /sys/kernel/security/lsm
    pacman-conf DownloadUser
    getent passwd alpm
    grep -E '^CONFIG_(SECURITY_LANDLOCK|SECCOMP_FILTER|LSM)=' /usr/lib/modules/$(uname -r)/config

The active list must include landlock. The CPH2201 packaging script checks
both the kernel options and the default LSM list. Installing an updated
boot image leaves the account, packages and sandbox settings intact.

If repository names fail to resolve, check the network separately.

    ip route show default
    resolvectl status
    getent ahostsv4 packages.denialwm.org

A database refresh only downloads repository metadata. Check Mesa package
compatibility above before upgrading this image. Avoid installing single
packages against a partially updated system.
