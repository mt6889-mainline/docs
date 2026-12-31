# Goodix G3s fingerprint bring-up

The CPH2201 uses a Goodix G3s optical sensor. Diagnostic 207 exposed it
to fprintd and native Denial Settings. The owner confirmed enrollment and
unlock. Diagnostic 210 also supports waking from the always-on display.
The enrollment criteria are unchanged.

## Waking from the always-on display

The [display-off event fix](display-port.md#display-off-completion-and-fingerprint-wake)
on boot 210 removed the five-second wait. In a sample of 15 contacts
from the always-on display, 13 reached a verification result. Two contacts
were cancelled after 165 ms and 120 ms. Both restored normal illumination
within 5 ms of cancellation. The next contact reached a result in each
case. A completed comparison alone does not establish a match.

## Verified on December 30, 2026

| Part | Result |
| --- | --- |
| Reset, power and exclusive access | Ten live cycles passed |
| Signed Goodix application | Initializes through Trustonic, lists templates successfully |
| Factory calibration | Loaded from the handset's preserved calibration files |
| Reader discovery | fprintd exposes one Goodix G3s optical reader with 21 enrollment stages |
| Native PIN provider | Trustonic PIN reset and subsequent verification succeed |
| Display connection | The presentation worker reaches `DFP1 waiting` and releases its descriptors on cancellation |
| Helper regression tests | All 17 ordinary tests pass on the host and ARM64 handset. The optional live compositor discovery test also passes |
| Finger capture | Signed app processes real images and accepts several samples |
| Illumination enable and restoration on hardware | Repeated acquisition transitions complete, with restoration logged after each contact |
| Enrollment and fingerprint use | Owner reports fully working after the earlier failed attempts |
| Extended rejection, rotation and suspend tests | Not yet recorded separately |

The current root filesystem has a locally rebuilt fingerprint helper and
G3s worker. The previous executables are preserved under
`/var/lib/mt6889-bringup/`. This deployment did not rebuild the complete
`fingerprint-phonewave` Arch package. The helper update persists in
userdata across boot image changes.

## Native PIN setup

These changes apply to the native Denial lock PIN. Droidloom's Android
credentials are separate. The owner approved switching the native PIN
provider and completed the account-password-authorized PIN reset in
Settings. The previous records are preserved, root-only, in
`/var/lib/mt6889-bringup/pin-before-trustonic207/`.

`trustonic-gatekeeper.socket` is enabled persistently on the current
installation. Future fingerprint boot tails select both `tee=trustonic`
and `gatekeeper=trustonic` in `phone.conf`. Keep the provider available
after a hardware-backed PIN has been enrolled. Do not change providers
or restore old credential records during a routine kernel update.

PINs, hardware authentication tokens and biometric templates are never
part of the source tree, build logs or test fixtures. The signed application
continues to validate authorization and performs biometric matching.

## Kernel and panel interfaces

- `/dev/mobicore` and `/dev/mobicore-user` provide the Kinibi transport.
- `/dev/tee_fp` controls reset, power and interrupt acknowledgement.
  SPI transactions remain owned by the signed secure application.
- `/dev/fp_illumination` is a root-only, exclusive descriptor for panel
  illumination. The compositor receives it from the privileged worker.
- The panel identifies itself as `oppo,cph2201-ana6705`. The profile uses
  the stock 190-pixel sensor circle, centered 193 pixels above the bottom
  of the 1080 × 2400 panel.
- Stock panel HBM brightens the entire panel. A compositor dim layer
  compensates around the sensor using the stock brightness-to-alpha table.
  Illumination remains global at the panel hardware level.
- Enable is limited to three seconds. Repeated enable requests do not
  extend the deadline. Close, blank and timeout restore normal mode.

The host illumination test compiles the actual callbacks against mocks.
It verifies command bytes, waits, error paths, brightness restoration
and timeout behavior. This test cannot measure optical alignment or
actual panel brightness.

```bash
python3 docs-mt6889/reno5pro/check-fp-illumination.py
python3 docs-mt6889/reno5pro/check-fingerprint-profile.py
```

The profile test uses synthetic firmware and identities. It checks
idempotence, provider selection and rejection of changed checksums,
wrong-handset firmware and missing Gatekeeper firmware.

## Stock firmware and boot packaging

The complete verified stock registry is required for the present build.
A reduced registry failed during secure SPI initialization. Do not infer
that an apparently unrelated registry file can safely be removed.

`devices/cph2201/boot/add-fingerprint.py` in Phonewave checks the handset
identity and every firmware checksum before staging the registry. The
firmware and private calibration files remain outside Git.

The full registry needs LZMA compression to fit the 32 MiB boot partition.
The optional fingerprint configuration requires `CONFIG_EROFS_FS_ZIP_LZMA`.
The shared boot-tail builder keeps LZ4 HC as its default. Normal radio
firmware is merged into the staged directory alongside the registry.

## Diagnostic findings

The original helper assumed `/proc/PID/task/PID/children` existed. This
kernel omits that optional procfs interface, so enrollment failed with
`Denial process unavailable`. The replacement reads parent IDs from
`/proc/PID/stat`. It retains the exact executable, unique immediate
child, user identity, socket ownership and connected peer checks.

The presentation command takes a sensor identifier such as `goodix-g3s`.
One diagnostic invocation supplied a profile pathname and exposed a
compositor panic while rejecting the request. Denial restarted
automatically. A subsequent invocation with the correct identifier
initialized successfully. A separate Denial commit fixes rejection of
invalid, unauthorized and busy session requests. All four headless tests
pass using the actual dispatch implementation and the locked Wayland
crate versions. The previous implementation fails all three rejection
tests. This compositor fix is committed on `dev` and has not been built
into a complete compositor package or deployed to the phone.

The physical attempt produced `1046` (`GF_ERROR_DUPLICATE_AREA`) and
subsequently `1154` (`GF_ERROR_NEED_CANCLE_ENROLL`). The original worker
treated both as recoverable retries, which fprintd displayed as a
center-finger prompt. The updated worker terminates a canceled attempt
and performs cleanup. It preserves the signed app's enrollment criteria.
No rejected or incomplete template is reported as successfully enrolled.

Factory calibration parameters and the base image load successfully.
The initial algorithm packet matches the handset's stock G3 HAL. The
earlier attempts failed the final registration check. The owner subsequently
reported fingerprint fully working without a further capture-setting change
or a change to the signed app's acceptance criteria. The exact cause of the
earlier failures has not been established.

## Remaining validation

1. Record separate checks for a different finger and PIN fallback.
2. Check locked-screen wake, rotation, repeated attempts and suspend.
3. Build and install the complete updated Arch package and a release
   boot image. The present confirmation applies to diagnostic 207 with
   the locally installed helper and G3s worker updates.
