# Droidloom camera component package

This Arch Linux ARM package installs the tested Android camera provider
without replacing Android partitions, storage or app data. It contains an
Android ARM64 executable for Droidloom's vendor namespace. It runs through
Android's linker and Binder libraries.

The current binary is built from Droidloom `5caa03a` on `main`. It includes
sensor-buffer rotation, correct stream proportions, combined YUV conversion
and frame reception that continues past Braun telemetry notifications.

## Build

Build the provider using Droidloom's Android build first. The local focused
build uses the frozen provider v4, device v4, camera-common v1, metadata v3,
graphics-common v7, common v2 and FMQ v1 AIDL interfaces. The regular Android
image build remains the preferred source of this executable.

Pass its absolute path through `DROIDLOOM_CAMERA_PROVIDER` when running
`makepkg`. The local default points at the tested production binary under
the project workspace. The recipe checks the ELF architecture, Android
linker and Binder dependency. It does not compile or download Android.

## Installed configuration

The test phone already has the following entry in `android_file_overrides`
inside `/etc/droidloom/cell.json`. All its other overrides are preserved.

```json
{
  "source": "/usr/lib/droidloom/camera/mt6889/provider",
  "target": "/vendor/bin/hw/android.hardware.camera.provider-service.droidloom"
}
```

Installing or removing the package does not edit the cell configuration or
restart Droidloom. Close camera clients before restarting Droidloom to load
a replacement. Preserve Android storage and all other overrides.

To return to the provider in the Android image, remove only this override
entry and restart Droidloom. The previous complete configuration is retained
on the test phone in the root-only directory
`/var/lib/droidloom/camera-override-backup`. Do not restore that whole file
over newer unrelated configuration changes.

Correct orientation and proportions were confirmed in Telegram and Touch
’n Go. Preview stutter remains under investigation. This package does not
claim that portrait video calls or sustained camera frame pacing are fully
validated.
