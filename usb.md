# USB host bring-up

[Hardware status](hardware.md) · [Build tools](reno5pro/README.md)

## Current result

Release 15 provides USB peripheral mode. The optional OTG diagnostic build
boots Denial, charges from the PC and exposes the USB network connection.
An accessory test on diagnostic 189 detected the hub and switched the
controller into host mode, but the hub received no usable bus power and
no mouse appeared. OTG remains incomplete.

The Type-C state machine repeatedly entered the source-attached state.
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
in a fixed source role and restores it before DRP toggling. Its physical test
is pending. The charger output improvement alone does not complete OTG.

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

These fixes are separate kernel commits. The optional charger output,
Type-C regulator connection and board configuration remain under test.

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

The check compiles the actual charger and Type-C callbacks against fault
stubs. Diagnostic 190 passed 1,488 charger cases and 65,541 Type-C cases,
covering register preservation, startup recovery, input detection, unsafe
attachments and injected I2C or regulator failures. This covers software
logic only.

The physical test records USB role, Type-C role, gadget state, charger
state, regulator state, USB enumeration and aggregate mouse event counts.
It records no pointer coordinates or key contents. Disconnect the PC,
connect the adapter and mouse briefly, then reconnect the PC. Verify
accessory power, enumeration, pointer movement, output shutdown and normal
PC charging. Repeat attachment and test the opposite USB-C orientation
before declaring OTG working.
