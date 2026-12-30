# Phonewave and Denial source update

On December 30, 2026, the local forks were updated from upstream main.
This source update was kept separate from the phone's installed system.

| Repository | Upstream revision | Local result |
| --- | --- | --- |
| Phonewave | `6027409` | `25d35ed`, with 36 separate commits above upstream |
| Denial | `66938f64` | Fast-forwarded to that revision, with no local source changes |

Both repositories retain `backup/pre-upstream-20261230T052352Z`.
Phonewave also retains `backup/post-rebase-before-message-cleanup`.
No commits were squashed.

## Conflict resolution

Phonewave retained 34 local commits individually. Three earlier preview
filter commits were superseded by upstream's replacement camera processing
implementation. Their denoising settings were migrated into the per-module
ISP files in a separate integration commit, `bad3729`.

The remaining integration commit, `25d35ed`, makes monochrome DNG export
return an explicit unsupported-format error. Monochrome preview and JPEG
processing remain available. Bayer DNG metadata would describe that sensor
incorrectly.

The integration preserves the G77 Mesa patch alongside upstream packaging
changes, the camera frame-rate command, boot-tail sensor descriptions and
the modem startup retry with the updated one-slot API. Commit subjects were
cleaned up individually. The source tree before and after the message-only
cleanup was identical at `c8d6ee90571f9736ab881b83ead01febf4db9d00`.

## Validation and publication

- Braun library tests passed all 81 tests.
- Dmail library tests passed all 222 tests.
- Release checks for all Braun and Dmail binaries passed.
- Braun formatting and Denial's architecture mapping test passed.

These host tests do not validate the G77 GPU paths on the handset or the
complete compositor. No compositor rebuild or installation was part of this
source synchronization. The phone's owner updated Denial separately.

The rebased history has not been pushed. Phonewave's fork remote is configured.
The local Denial checkout currently has only the upstream remote configured,
so a destination fork must be identified before publishing there.

Local build and rebase logs are in `.work/upstream-sync/`. They stay outside
the kernel history.
