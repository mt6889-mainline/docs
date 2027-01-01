# Native hardware interface tests

These tests require root on the AArch64 phone, the opt-in APU kernel and
matching private firmware supplied through the Linux firmware loader.
They use synthetic buffers and save no camera frames or user data.

Build with a native C compiler using `-O2 -Wall -Wextra -Werror` and
`-I..` for the exported `mt6885-apu.h`. Run each executable as root.
Cross builds require an AArch64 glibc sysroot and matching linker.

- `model-io.c` checks the fixed ABI layout, invalid requests, user-pointer
  faults, privilege checks, overlapping input/output and concurrent callers.
  It requires the portrait-model diagnostic image and performs 31 checks.
- `vpu-access.c` opens the VPU0 boot diagnostic as root, then confirms that
  an inherited descriptor returns EPERM after dropping UID, GID and groups.
  Pass `mailbox_test`, `loader_test` or `fault_work` to check an additional
  diagnostic file. It submits no VPU command when the privilege check works correctly.

Keep a recovery path available during driver bring-up. A hardware timeout
retains DMA backing until reboot by design. These tests install no firmware
and change no persistent settings.
