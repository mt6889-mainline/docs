# MT6885 board buses, clocks, SMI and CMDQ

[Overview](README.md) · [Hardware results](hardware.md) · [Validation](validation.md)

## Current status

GPIO, pin control, the enabled AP I²C buses, clock providers, SMI and both
CMDQ engines work on the Reno5 Pro board. Diagnostic 304 tested kernel
`c6b000b2f` with stock voltage settings and the normal installed system.
APU experiments remain on their separate branches.

| Component | Evidence |
| --- | --- |
| GPIO and pin control | All 227 pin/function/interrupt definitions and 2,082 fields in 13 register tables match the MT6885 vendor source. Live mode, direction, level and electrical readback succeeded for all 220 physical pins. GPIO v2 returned information for all 227 lines. |
| AP I²C | Nine enabled adapters have the correct bus pins and clocks. All 14 expected clients bind. One hundred read-only transactions per bus completed, totalling 900 reads. Kernel completion tracing reported successful transfers on every bus. |
| Clocks | All 66 top-clock muxes and 510 parent selections match the vendor definitions. The live tree contained 457 clocks, with no orphan clocks or enabled clocks reporting zero rate. All four codec clock controllers passed 100 runtime power cycles each. |
| SMI | Both common devices and all seven enabled local arbiters bind. Every arbiter returned its expected throttle and software configuration after resume. The four video arbiters and CAMSV arbiter each passed 100 runtime power cycles. |
| CMDQ | GCE-D and GCE-M simultaneously completed 10,000 packets each. Every packet performed writes, masked writes and memory copies into a private coherent DMA buffer. Every byte was checked, including sentinel regions. Each packet contained 4,616 command bytes, exercising command-buffer chaining. |

No new CMDQ clock-vote warnings, SMI busy or sleep-protection warnings,
reference-count errors, IOMMU faults, RCU stalls or kernel oopses were
reported during the diagnostic 304 stress run. The tested idle video
and camera power domains returned to the off state afterward. Three
separate CAMSV streams also delivered 60 frames each at 30.00 fps using
the IMX319's built-in colour bars. Frames went directly to `/dev/null`,
the pattern control was restored to disabled, and LARB14 suspended
without warnings afterward.

These results cover the board's enabled devices. They do not electrically
exercise every unused pin, alternate function or interrupt. AP I²C1
remains reserved for the SCP sensor hub. I²C10–13 have no confirmed board
wiring. SPI and UART transfers, unused clock gates and maximum sustainable
multimedia bandwidth remain outside this validation. Functional failures
in vibration or video decoding remain separate peripheral-driver work.

## Fixes found during validation

Three kernel commits address reproduced power-management problems.

- `09e23af6b` removes an extra runtime-PM put after a failed
  `pm_runtime_resume_and_get()`. The helper already restores the usage
  count on failure. The extra put could underflow or consume another
  user's reference.
- `4aa6caa56` uses the acknowledged local sleep handshake on CAMSV
  arbiter 14. Its STAT register stays busy even with no outstanding
  transactions. The driver now waits for SLP_PROT_RDY before gating
  clocks and clears protection before restoring ports. A timeout leaves
  the suspend reference and clocks intact. Other arbiters keep their
  existing sequence.
- `c6b000b2f` makes the VDEC CORE domain a child of VDEC SOC while retaining
  the MDP isolation dependency. Before the fix, CORE runtime resume
  reported success while its registers read zero and configuration
  writes did not stick. Holding SOC awake restored access. The hierarchy
  now supplies that dependency automatically and permits idle power-off.

An earlier test also exposed a diagnostic ordering error. Packet completion
can wake its waiter before the interrupt handler drops its internal clock
vote. The test now drains its reserved channel before releasing the client
vote. Diagnostic 304 completed without those warnings. No CMDQ production
code was changed to suppress them.

## Host checks

Run these commands from `/mnt/kernelstuff/project-mainline`. Temporary
files stay in `.work/board-buses`.

```bash
export TMPDIR=$PWD/.work/board-buses/tmp
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR"
T=docs-mt6889/reno5pro
python3 "$T/check-board-buses.py" --kernel linux-7.4 \
    --vendor android_kernel_oppo_mt6889
python3 "$T/check-topckgen.py"
python3 "$T/test-board-buses.py"
python3 "$T/test-smi-runtime.py"
python3 "$T/test-smi-sleep.py"
```

The board utility compares source definitions and reads live state. Its
23 synthetic tests cover malformed pin tables, incorrect muxing, missing
clients, clock failures, incomplete transfers, inaccessible SMI registers
and diagnostic staging cleanup. The SMI harnesses compile the actual
kernel functions against mocked PM and register operations. They pass
3,602 runtime-reference and 3,302 sleep-handshake assertions. Mocked
acknowledgements exercise timeout handling without deliberately hanging
the phone.

The updated SMI device-tree schema is stored at
[Documentation/devicetree/bindings/memory-controllers/mediatek,smi-larb.yaml](Documentation/devicetree/bindings/memory-controllers/mediatek,smi-larb.yaml).
Its meta-schema check and focused validation of all matching nodes in the
peripherals DTB passed. The changed kernel patches pass checkpatch. A
`W=1` component build retains three pre-existing warnings in the legacy
SMI driver and adds none.

## Build the opt-in diagnostic

The [staging wrapper](reno5pro/stage-board-test.py) temporarily adds the
[diagnostic client](reno5pro/cmdq-selftest.c), a Makefile entry and two DT
nodes. It restores source files after the build command exits, including
an ordinary build failure. Concurrent edits are preserved and reported
as an error. Avoid concurrent builds against the same source and output
directories while staging is active.

The nodes reserve unused GCE channel 8 on each engine. No command is
submitted at probe. Commands target only the diagnostic's private RAM.
There is no userspace interface for arbitrary physical addresses. The
SMI report reads known arbiter registers while holding runtime references.
The I²C test reads known IDs or voltage registers through existing clients
and restores their runtime state. It does not scan addresses, request
GPIO outputs, capture camera images or play audio.

For the current configured Phonewave build, compile through the wrapper.

```bash
python3 docs-mt6889/reno5pro/stage-board-test.py -- bash -c '
    set -e
    export RENO_DISPLAY=phonewave JOBS=4
    source docs-mt6889/reno5pro/env.sh
    kernel_make W=1 drivers/memory/mtk-smi-downstream.o \
        drivers/misc/mediatek/cmdq/mailbox/mt6885-board-test.o
    kernel_make Image mediatek/mt6885-oppo-reno5pro-peripherals.dtb
'
```

Use the existing [Phonewave image workflow](phonewave.md) to package and
verify this kernel before flashing **boot only** through LK fastboot.
The optional `--trace` check requires `CONFIG_ENABLE_DEFAULT_TRACERS=y`
and tracefs mounted. It enables only `i2c_result` in a private tracing
instance. No I²C payloads are traced.

## Live checks

Copy the Python tools to `/run/board-buses` on the phone. Close camera and
codec users before the runtime-PM cycles. The cycle check requires each
target to start suspended with automatic PM enabled and restores its
original control value on exit.

```bash
sudo python3 /run/board-buses/check-board-buses.py --live
sudo python3 /run/board-buses/check-board-buses.py --cycle-pm 100
sudo python3 /run/board-buses/exercise-board-buses.py \
    --trace --batches 100 --pause 0.2 --i2c-reads 100
```

The exercise requires the opt-in diagnostic. It checks all seven SMI
configuration readbacks, I²C completion counts, both CMDQ packet counters
and fresh kernel warnings. A `/dev/kmsg` overflow is an error. The default
run is shorter, and both the repeat count and pause are bounded.

For diagnostic 304, runtime cycling and the CMDQ exercise ran concurrently.
The extra 20 I²C3 completions came from normal regulator accesses. Every
traced transfer completed its requested message count.

## Return to a normal build

The wrapper restores source files, but the output Image still contains
the diagnostic until rebuilt. Build Image again after staging has ended.
Check that `cmdq_test_probe` is absent from System.map and no `cmdq-test-*`
nodes remain in the embedded board tree. Restore any diagnostic tracing
configuration before packaging the normal image.

Diagnostic clients and these tools stay in `docs-mt6889`. Kernel history
contains only the production fixes. Tests never change CPU, GPU or DRAM
voltage settings and never select suspend-to-RAM.

## Installed image verification

Build 305, kernel build number 225, is installed through LK fastboot.
Only the boot partition was flashed. It uses the three production fixes
through `c6b000b2f` and retains the existing system tail and diagnostic
USB SSH access. The temporary CMDQ clients and test DT nodes are absent.
The kernel configuration matches the saved pre-test configuration, with
the extra tracing option removed and Rust Binder preserved.

The installed image passed the live GPIO, pinctrl, I²C, provider and
clock-tree audit, followed by another three runtime power cycles on
each of the nine tested devices. No camera test pattern remains enabled.
No APU code was merged, and no application services were manually stopped
or reconfigured.

An additional `systemctl suspend` request was rejected by an active block
inhibitor before entering kernel sleep. The inhibitor was left intact.
This extra system-suspend regression remains unverified on build 305.
Earlier suspend-to-idle results remain in [the power guide](power.md).
Suspend-to-RAM was never requested.
