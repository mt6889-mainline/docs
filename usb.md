# USB host bring-up

[Hardware status](hardware.md) · [Build tools](reno5pro/README.md)

## Current result

Release 15 provides USB peripheral mode. Diagnostic 203 also powers an
external USB2 hub and receives mouse input in both USB-C orientations,
as confirmed by the owner. Keyboard input was verified on diagnostic 201.
A 125-second untouched check on diagnostic 203 retained the hub and
receiver throughout and recorded 5,580 relative-motion events. The trace
identifies that longer check as CC1. A longer CC2 check remains useful.
Only input-event counts were retained.

Two separate faults prevented reliable host operation.

- The USB2 PHY disconnect threshold fell back to four. LK and the vendor
  board configure eleven. Setting four disconnected the hub and receiver
  within three seconds. Restoring eleven and reprobing the host restored
  both devices. The board now supplies the existing discth property.
- At default Rp, MT6360 briefly reported Ra instead of Rd on the active
  CC pin after source startup. TCPM immediately detached. A bounded raw
  capture measured pulses of 1.65–2.08 ms while VBUS remained present.
  Deferring CC notification during three observation windows let the hub
  enumerate in all three trials.

The new MT6360 IRQ path rechecks the specific Ra report after 3–4 ms.
It applies only while the external regulator is sourcing at default Rp,
with fixed source termination and no other enabled alert pending.
Persistent Ra still reaches TCPM. An open pin follows the existing path.
The fix does not mask alerts, raise advertised current or disable VCONN
protection. Diagnostic 203 includes this recheck with normal xHCI DMA
addressing and no temporary context dumps.

The kernel fixes are committed separately and published on mainline/mt6889
through 2c0e8872ff35. Diagnostic 204 adds CONFIG_HIDRAW to the optional OTG
profile. The Logitech 046d:c53f receiver binds all three HID interfaces and
creates hidraw0, hidraw1 and hidraw2. Its vendor interface previously
failed with "device has no listeners, quitting". That warning is absent
with raw HID enabled. The owner confirmed operation, and the input monitor
recorded 6,098 relative-motion events. This short test does not replace
the pending longer CC2 check or exercise receiver configuration commands.

Android ueventd still attempts ownership changes for host evdev nodes absent
from its sealed input directory. The "Cannot chown /dev/input/event..."
messages come from Android. Host evdev nodes were created and received
input during the same attachment. The directory stays isolated so Android
cannot bypass compositor focus or receive duplicate physical keys. No
permissions were relaxed or host device-node bind mounts added. Android
raw-HID visibility during an attachment was not checked.

PC reconnection disables the accessory regulator, restores USB networking
and resumes charging. Droidloom remains active. The source converter
previously measured 4.925–5.000 V under roughly 180–205 mA of hub load.

The optional OTG profile is still a diagnostic configuration. Diagnostic 204
remains installed after the owner took the phone. Temporary log followers
were stopped and the Wi-Fi diagnostic login was removed. A daily-use release
with OTG has not yet been handed back.
Storage and sustained data transfers remain unverified. The old automatic
recovery timer stays disabled.

## Controlled comparisons

Diagnostic 202 added CONFIG_I2C_CHARDEV to compare TCPC behavior while
leaving the hub untouched. Raw status reproduced active-CC loss separately
from the earlier cable-flip intervals. Later captures showed an enumerated
hub with four powered ports, no overcurrent and no downstream attachment.
Those captures alone did not establish receiver operation.

The following temporary comparisons did not establish an additional fix.
Each completed test restored the changed register or normal TCPM policy.

| Comparison | Observed result |
| --- | --- |
| Disable TCPCI bleed discharge | No stable receiver attachment |
| Use the vendor inactive-CC termination | No stable receiver attachment, timing remains inconclusive |
| Disable the MT6360 I2C timeout reset | Repeated active-CC loss |
| Disable TCPC automatic idle | Repeated active-CC loss |
| Use the vendor discharge-control combination | Repeated active-CC loss |
| Disable automatic Rp detection before fixed-source attachment | Neither comparison phase reached attachment, so inconclusive |
| Disable automatic Rp detection early during normal dual-role attachment | Twelve early updates, repeated active-CC loss, no hub in either baseline or the comparison |

Wi-Fi diagnostics temporarily became unreachable during this work. A later
snapshot found the Type-C worker and IRQ thread sleeping normally, with the
expected alert mask restored. It did not establish a CPU freeze. All bounded
sleep-target masks were removed and the original role policy was restored.

## Recheck validation

The host-side check compiles the actual IRQ callback against a register
model. Immediate processing reproduces a modeled false detach. The recheck
passes 1,048,836 combinations of source state, orientation, termination,
CC status, alerts and I2C read errors. AddressSanitizer and UBSan also pass.
The model cannot establish electrical timing or replace the physical test.

Run the checks from the project directory.

    python3 docs-mt6889/reno5pro/check-usb-cc.py
    python3 docs-mt6889/reno5pro/check-usb-otg.py
    python3 docs-mt6889/reno5pro/check-usb-vconn.py

## Physical test history

On diagnostic 189, Type-C repeatedly entered the source-attached state.
Each attempt enabled the MP2650 regulator, then timed out after 480 ms
because the Type-C controller did not detect VBUS. Reconnecting the PC
restored the sink role and USB networking. This establishes accessory
detection and a working return to peripheral mode, while leaving the
converter startup and electrical output unresolved.

Diagnostic 190 adds the vendor MP2650 burst-mode and boost-startup
sequence, including the 10 ms settling interval. It preserves the previous
burst setting and restores the charging controls after disabling output.
Its hub test produced 59 distinct output samples between 4.925 and 5.000 V.
The owner saw the hub LED blink and eventually stay on. No working pointer
was observed. TCPM repeatedly lost the active Rd termination about 12 ms
after reaching SRC_READY and restarted attachment. The host saw a brief
high-speed connection followed by an invalid-context error. No hub or mouse
enumerated successfully.

Diagnostic 191 adds the vendor handling that disables automatic Rp detection
in a fixed source role and restores it before DRP toggling. The owner saw
the hub appear, and Linux enumerated USB2.0 HUB 214b:7260 with four ports.
The initial CC bounce and later resets still occurred. No mouse input was
recorded.

Diagnostic 192 recorded a receiver connected on hub port 4. The hub reported
all four ports powered with no overcurrent. Keeping the hub awake did not
resolve the problem. Port reset was followed by a disconnect, and xHCI
reported address/context command completion 0x11, a parameter error.

Diagnostic 193 synchronizes the USB PHY role with the MT6885 wrapper role.
It also measured the converter under hub load. Output stayed near 5 V at
roughly 180–205 mA, with good charger health. The hub still failed to
enumerate reliably. This does not establish a PHY fix.

Diagnostic 194 captures the rejected command context. Input context and
endpoint rings were allocated above 4 GiB. Diagnostic 195 tests a 32-bit
host DMA limit on MT6885 to distinguish an address aperture issue. Its
physical test did not enumerate the hub, and the controller later
timed out while stopping its command ring. This experiment was removed.
No general xHCI error is suppressed or treated as success.

Diagnostic 198 recreates the xHCI child for each host session. The tested
disconnects removed the host cleanly and restored PC USB networking. The
external hub still failed during setup-context commands with completion
0x11 and error -22.

Diagnostic 199 repeats the 32-bit DMA experiment with that lifecycle
change. During the first attachment, Linux read the external 214b:7260
hub descriptors and bound its four-port hub driver. The hub repeatedly
disconnected about 350 ms after detection, including while resetting a
downstream port. A later attachment still rejected a setup context whose
DMA addresses were below 4 GiB. This result leaves the DMA limit
experimental and does not establish the controller's address aperture.

The later live trace recorded SRC_READY followed by loss of the active Rd
termination roughly 14 ms later, then output shutdown and another attach
attempt. The owner observed the matching LED flicker. The vendor MT6360
driver arms VCONN overvoltage and reverse-voltage protection before
enabling VCONN and removes protection after disabling it. The mainline
driver had no corresponding callback. Diagnostic 200 adds this sequence,
checks the vendor fault status and keeps protection enabled if an I2C
failure prevents switching VCONN off. Whether this fixes the observed
attachment loss still requires a physical test.

## Host role lifecycle

The MT6885 change recreates the xHCI platform child for each host session
on this single-port controller. It removes the host before switching
the PHY and shared port into device mode. A fresh host probe resets xHCI
and allocates its queues before the port generates a new connection event.
Gadget disconnect runs while the device controller is still powered.
Failed host creation restores device mode and balances acquired references.
Other controller configurations retain their existing child lifetime.

This uses normal driver probe and removal. The source no longer contains
the temporary xHCI context dump or repeated converter and CC log messages.
Diagnostic 201 booted, received mouse and keyboard input and restored PC
USB networking after returning to peripheral mode. Both diagnostic images
passed boot-image signature and checksum checks. The peripheral-only MTU3
and MP2650 objects also compile. That profile emits bindgen enum-forward-
declaration warnings while regenerating Rust bindings. The changed C files
compile without diagnostics.

Strict patch-style checks pass. The actual C callbacks pass 2,099 offline configuration, ordering, failure and repeated
session cases. Running the original role worker against the same ordering
assertions reproduces its host-to-device failure. These tests model the
driver lifecycle and do not prove that a physical hub or mouse works.
The three callback suites also pass AddressSanitizer and UndefinedBehaviorSanitizer
checks. LeakSanitizer is unavailable under the host execution environment,
so leak detection was disabled for that extra run. Reference balancing is
checked explicitly by the role test.

The MT6893 reference has an explicit host stop/restart sequence and gadget
disconnect before handing over the shared port. The MT6877 reference uses
the unchanged upstream role worker and describes a sink/device connector.
Its integrated charger regulator cannot replace this board's external
MP2650 and two GPIO gates. Neither reference justifies a 32-bit DMA limit.

The supplied MT6893 attempt also describes the I2C supply dependency and
missing VBUS alert problems. Those match issues already addressed here.
Its login-manager changes concern a different userspace setup and were
not applied. Its proposed OTG result is still described as untested.

## Independent fixes

* MT65xx I2C checks for a controller-local bus supply before requesting it.
  Searching the TCPC child for its VBUS supply created a circular dependency
  between the I2C controllers and blocked display and charger startup.
* MTU3 applies MT6885 VBUS forcing when starting gadget mode and clears
  the USB2 OTG selector while forcing the gadget signal. This restored
  peripheral enumeration with the dual-role driver enabled.
* MT6360 unmasks Type-C alerts after installing the interrupt handler and
  restores them after a controller reset. The PC connection now reaches
  SNK_READY, and accessory attachment generates CC interrupts.

These fixes are separate kernel commits. The verified optional MP2650
5 V regulator is committed as 8cbac755e. Its default behavior remains
unchanged without the accessory-supply child in the board tree. The host
lifecycle change, Type-C regulator connection and OTG board configuration
are committed separately. Opposite-orientation attachment remains under test.

## Power control

The board's MP2650 generates 5 V. GPIO 129 enables its external OTG path.
GPIO 30 disables the charger input during source operation. Both mappings
and the startup sequence come from the device's vendor source and live
board tree.

The diagnostic output is limited to 500 mA. Type-C advertises default USB
power and USB PD is disabled for this bring-up. The Type-C driver enables
the boost regulator only after checking a source-side Rd attachment and
confirming that external VBUS is absent. Connecting a powered PC keeps
the regulator off.

The startup sequence disables charging before enabling boost. Failure
recovery first lowers the external output gate, stops boost and closes the
protected register access. It restores saved converter and charging values
when communication permits. A failed I2C operation is reported to the
caller and retains restoration state for a subsequent attempt.

## Repeat the checks

Set RENO_OTG=1 with the Phonewave build helper to select the optional
configuration and embedded device tree. Keep a known-good release boot
image and its checksum available. Use LK fastboot to flash boot only.
The diagnostic login and recovery timer are temporary test infrastructure
and must be removed before handing back a daily-use release.

Run the host checks from the project root.

    python3 docs-mt6889/reno5pro/check-usb-otg.py
    python3 docs-mt6889/reno5pro/check-usb-role.py --baseline 8cbac755e
    python3 docs-mt6889/reno5pro/check-usb-vconn.py

The check compiles the actual charger and Type-C callbacks against fault
stubs. Diagnostic 190 passed 1,488 charger cases and 65,541 Type-C cases,
covering register preservation, startup recovery, input detection, unsafe
attachments and injected I2C or regulator failures. This covers software
logic only. The binding file has been parsed as YAML. Full dt-schema
validation has not been run because that validator is unavailable here.

The VCONN check compiles the actual MT6360 callbacks together with their
TCPCI caller. It passes 66,856 protection, fault-status, I2C-failure and
repeated-toggle cases. The original TCPCI path reproduces the missing
protection sequence in the register model. AddressSanitizer and
UndefinedBehaviorSanitizer also pass with leak detection disabled for the
host environment. These checks establish software ordering, with no claim
that they reproduce the electrical disconnect.

The physical test records USB role, Type-C role, gadget state, charger
state, regulator state, USB enumeration and aggregate mouse event counts.
It records no pointer coordinates or key contents. Disconnect the PC,
connect the adapter and mouse briefly, then reconnect the PC. Verify
accessory power, enumeration, pointer movement, output shutdown and normal
PC charging. Repeat attachment and test the opposite USB-C orientation
before declaring OTG working.
