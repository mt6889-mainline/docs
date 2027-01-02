# DRAM speed and voltage controls on the Reno5 Pro

[Overview](README.md) · [Hardware results](hardware.md) · [Denial Mobile](phonewave.md)

The CPH2201 on [release 12](phonewave.md) starts with automatic DRAM
scaling, the original CPU, CCI and GPU voltage tables and VCORE gear 3.
Changes take effect immediately. Rebooting restores these defaults. The
tool installs with the kernel on the boot partition. It needs Python 3
on the phone.

## Set the DRAM speed

Run these commands in the phone's Linux terminal. The first trial requests
3068 MT/s for ten seconds and restores your previous request.

    p=/usr/lib/modules/$(uname -r)/libexec/cph2201-voltage
    sudo "$p" show
    sudo "$p" dram 3068 --seconds 10

To keep a request active until you change it or restart the phone, omit
`--seconds`. To resume automatic scaling, select `auto`.

    sudo "$p" dram 2366
    sudo "$p" show
    sudo "$p" dram auto

| Setting | Effect |
| --- | --- |
| auto | The CPU interconnect requests memory bandwidth as CPU demand changes. |
| 1534, 1866, 2366, 3068, 3733 | Select a transfer rate in MT/s. Higher rates can increase power use. |

The DRAM line shows the physical interface rate first and your request
second. A manual setting replaces the CPU bandwidth hint. It leaves CPU
frequency scaling, the devfreq minimum, firmware and other clients active.
A higher independent request can keep the memory faster. The stock
controller masks the 800 and 1200 MT/s levels. The tool rejects both.

## Try a voltage change

**Save your work first.** Undervolting can freeze the handset or corrupt
unsaved data. Start with one short trial on one domain. The following
examples each restore the prior setting before returning.

    sudo "$p" trim little -6250 --seconds 10
    sudo "$p" trim big -6250 --seconds 10
    sudo "$p" trim cci -6250 --seconds 10
    sudo "$p" trim gpu -6250 --seconds 10
    sudo "$p" vcore 2 --seconds 10

The offset is in microvolts. The kernel accepts zero through −25000 in
6250 µV steps. Only the first negative step has short on-device test
coverage. The CPU and CCI floor is 650 mV and the GPU floor is 625 mV.
The reported selector is a PMIC setting. It can remain visible while the
GPU is powered down.

The CPU interconnect (CCI) and the A55 cluster share VPROC2. Each sets its
own minimum voltage. The higher request wins. At 945 MHz, for example,
the CCI requested 762500 µV with one step of trim. With the A55 cores
at 1287 MHz, the shared selector stayed at 787500 µV. The tool reports
both values. To clear only the CCI offset, run the following command.

    sudo "$p" trim cci 0

VCORE is the shared memory and multimedia supply. Gear 3 keeps the boot
floor of 725 mV. Gear 2 switches the multimedia clocks to their next
supported step before allowing the rail to drop. Either the fastest DRAM
rate or a multimedia clock request can raise it again. The voltage for
gear 2 depends on the chip's factory bin.

## Reset and recovery

    sudo "$p" reset
    sudo "$p" show

Check for four zero trims, VCORE floor 3 and DRAM request auto. A timed
trial can last 1 to 3600 seconds. The tool serializes writers and restores
the previous request on normal completion, Ctrl+C, hangup or termination.
It leaves a setting alone if another writer has changed it. A forced kill
or kernel hang prevents cleanup. Reset or reboot before another trial.

## What the handset tests cover

| Domain | Setting | Nominal selector | With −6250 µV |
| --- | ---: | ---: | ---: |
| Cortex-A55 | 1287 MHz | 787500 µV | 781250 µV |
| Cortex-A77 | 1526 MHz | 793750 µV | 787500 µV |
| CCI with A55 at minimum | 1030 MHz | 793750 µV | 787500 µV |
| Mali-G77 | 614 MHz | 650000 µV | 643750 µV |

On diagnostic build 169, both clusters completed 16 frequency steps in
each direction. All 64 CCI readings matched their required operating
points within PLL rounding. With the CCI offset active, the test checked
all 16 CCI frequencies, the CCI request, the shared selector, the SRAM
voltage gap and a 4 MiB memory pattern. The GPU reached all six operating
points. Each offset survived a frequency change and reset to baseline.

The DRAM test ran nine steps up and down at each VCORE floor. Each step
matched three PHY readings and preserved a 16 MiB pattern. At gear 2 the
PMIC reported 650 mV at 1534 through 3068 MT/s and 725 mV at 3733 MT/s.
At gear 3 it stayed at 725 mV. A separate devfreq minimum of 3068 MT/s
took priority over a request for 1866 MT/s. Removing that minimum restored
1866 MT/s. Switching back to automatic mode restored the latest CPU request
at both low and high CPU demand. The PHY sometimes held 2366 MT/s briefly
during a downshift. The source of that transient is unconfirmed.

The tests rejected nine invalid DRAM settings and eight invalid CCI
offsets. A timer and a termination signal each restored the previous
setting. These short checks cannot establish long-term stability.

The cooling check temporarily lowered each passive threshold in turn.
All eight CPU zones and both GPU zones activated their cooling device
and returned to state zero. The test restored the 80 °C passive trips
and left the 105 °C critical trips alone. This checks the cooling path
without heating the handset to the trip points.

Read the MP2650 input current and BQ28Z610 battery current separately.
USB can supply power while the battery still discharges under load.
The charger driver reports status, health, input voltage and current.
It leaves charge limits under firmware control.

## Repeat the CCI check

Save your work and let the phone cool at idle. The test changes both CPU
governors to userspace, briefly exercises the full frequency range and
applies a single negative step to the CCI. Start at the default settings.
Copy [check-cci.py](reno5pro/check-cci.py) to the phone and run it there.

    sudo python3 -IB check-cci.py --exercise
    sudo "$p" show

The test restores schedutil and the zero offset on normal exit or a
handled interruption. Reboot if it cannot finish cleanup.

## Check factory calibration offline

Run `python3 reno5pro/check-eem.py` from the project root on the build
host. It needs the built board DTB, the kernel's device tree compiler and
the private stock captures live.dtb, eem_freq and eem_status in .work/device.
Keep those files local. The [checker](reno5pro/check-eem.py) prints no
raw calibration words. The stock 2.6 GHz segment selects the L_HI design
fields and the B_HI DC pair for the upper A77 bank. The lower A77 bank
reports the combined voltages. All 48 board operating points and 64 bank
percentages matched. All 48 stock selectors were monotonic within each
domain and fell within the stock bounds. Live EEM INIT02 calibration and
automatic per-chip voltage changes remain disabled.

## Driver interfaces

| Path under /sys | Values |
| --- | --- |
| class/devfreq/cci/device/dram_rate_mts | CPU bandwidth request in MT/s. Zero selects automatic scaling. |
| class/devfreq/cci/device/voltage_offset_uv | CCI offset in µV |
| class/devfreq/cci/device/voltage_vote_uv | CCI request before combining it with the A55 request, in µV |
| class/devfreq/10012000.system-controller/cur_freq | Active PHY rate in transfers per second. Divide by one million for MT/s. |
| class/devfreq/10012000.system-controller/device/vcore_min_gear | Shared rail floor, 2 or 3 |
| class/devfreq/10012000.system-controller/device/vcore_now_uv | VCORE selector in µV |
| devices/system/cpu/cpufreq/policy{0,4}/voltage_offset_uv | A55 and A77 offsets in µV |
| class/devfreq/13000000.gpu/device/voltage_offset_uv | GPU offset in µV |

Each offset has a sibling `voltage_now_uv` file. Separate reads can span a
frequency change. The [tool](reno5pro/voltage.py) retries when it detects
one during a sample.

## Supported sleep policy

Suspend-to-idle is the supported system sleep mode. The Phonewave profile
requests `freeze` directly and excludes hibernation. The power key, RTC
and modem remain wake sources. The owner confirmed power-key wake on the
first press. Optional suspend-to-RAM experiments are paused at the owner's
request. Leave the existing suspend-to-idle policy in place.

Diagnostic 217 completed a 31.5-second suspend-to-idle interval ending at
the RTC alarm. A second interval ended after 54.8 seconds on the modem
interrupt. Each CPU's suspend-to-idle entry counter increased once for its enabled
power-off state during each interval. All eight CPUs were online after wake, with
zero recorded RCU stalls and kernel oopses. These counters do not measure
battery energy or establish a standby power figure.

A separate freezer failure on diagnostic 215 kept an Android directory
reader waiting on its frozen FUSE server for 20 seconds. The kernel fix
allows that killable request wait to freeze too. It applies to the common
freezer stage used by suspend-to-idle. The later tests completed that
stage without the observed timeout. Commit `aba97fc36` contains this fix.
Diagnostic 219 removes the temporary deep-sleep measurements and the
unproven timer and Wi-Fi ownership changes while retaining the freezer
fix. Three consecutive suspend-to-idle cycles woke on the RTC after
31.0, 31.2 and 31.4 seconds. All three restored the normal sleep policy,
kept all eight CPUs online and finished with zero suspend failures, RCU
stalls and kernel oopses. AOD remained enabled, and Denial, Droidloom and
Wi-Fi were active after the checks.

The first unplugged check on diagnostic 219 exposed a separate automatic
sleep blocker. Both charger inputs went offline and the Type-C partner
disappeared, but the gadget remained configured with USB network carrier
up. The USB sleep inhibitor consequently stayed held throughout the
600-second interval. No CPU entered suspend-to-idle. The gauge fell by
18 mAh during that awake interval. This coarse reading is unsuitable as
a standby power figure.

Diagnostic 220 fixes MT6885 role detachment in the kernel. It disconnects
the gadget and stops its MAC when the external Type-C controller reports
no role. Reattachment starts device mode again. System resume leaves a
detached gadget disconnected. Other controllers retain their existing
default-role behavior. The USB inhibitor service needs no workaround.

With the normal services running, unplugging diagnostic 220 changed the
gadget to `not attached`, cleared USB carrier and released its sleep
inhibitor. Denial then requested suspend automatically. All eight CPU
sleep counters increased, timekeeping recorded 44.7 seconds asleep and
USB networking returned on cable insertion. The ambient switch remained
enabled. Suspend failures, RCU stalls and kernel oopses stayed at zero.
The owner deferred the longer battery measurement, so battery-drain
improvement remains unmeasured.

Use [check-sleep.py](reno5pro/check-sleep.py) on the phone to read the
sleep policy and CPU idle support. `--interval 120` compares counters
across two minutes of elapsed time, including any intervening sleep.
It never requests sleep, changes settings or clears logs.

    python3 -IB check-sleep.py
    python3 -IB check-sleep.py --interval 120

Interrupt deltas include awake work at both ends of the interval. A modem
interrupt alone does not establish an unnecessary wake. Preserve radio
wake until its cause is known. Measure unplugged battery consumption
before claiming lower standby power. Keep always-on display enabled when
comparing the owner's normal configuration.

Run `python3 -IB docs-mt6889/reno5pro/test-sleep.py` from the workspace
on the host to check the counter parser with synthetic data.

Run `python3 -IB docs-mt6889/reno5pro/test-mtu3-role.py` on the host to
compile the actual USB role and sleep callbacks against mock hardware.
The fixture checks 5,136 attachment, detachment, host, fallback, power
management and failure cases. `--sanitize` adds address and undefined
behavior checks. Both runs pass with the fixed source. Testing the
preceding kernel revision with `--revision aba97fc36` reproduces the
stale gadget connection assertion. The tests keep their temporary build
files under the workspace's `.work/usb-disconnect-tests` directory.

## Charger status

The [battery and sensor checks](battery-sensors.md) cover charge-event
latency, all ten CPU/GPU cooling paths and the later unplugged s2idle
observation. The latter recorded 945.8 seconds suspended without a
suspend failure. Its reconnecting endpoint prevents a reliable standby
energy estimate.

The battery status follows the MP2650 input and charge phase. Signed pack
current remains an independent reading. Charging pause restores automatic
charging before suspend, on invalid battery readings and on expiry. The
input detector now triggers rapid updates when a cable changes. The owner
confirmed that the delayed charging indicator is fixed.

USB host mode has owner-confirmed hub, mouse and keyboard operation in
both plug orientations. The OTG supply is limited to 5 V and 500 mA.
Sourcing VBUS holds the system awake
so the charger's existing watchdog can continue to be serviced. Disconnect
an OTG accessory to allow system suspend.
