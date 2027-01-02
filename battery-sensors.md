# Battery, thermals and board sensors

[Overview](README.md) · [Power controls](power.md) · [Hardware results](hardware.md)

## Current results

| Component | Result | Remaining validation |
| --- | --- | --- |
| Battery gauge | Working voltage, signed pack current, temperature, state of charge and learned capacity | Independent capacity and aging measurements |
| Charger | Working input readings, charge-phase reporting and reversible charging pause | Other power adapters, sustained charging and fast-charge negotiation |
| Thermal control | Working readings from 17 SoC sensors and the battery, cooling response on eight CPU and two GPU zones | Sustained workloads and comparison against reference temperature measurements |
| Compass | Working calibrated heading through Steinerd's Linux IIO backend | Absolute heading error and performance around magnetic interference |
| Ambient light | Working raw response and native sensor-service delivery | Calibrated lux and automatic brightness across display content and outdoor conditions |
| Startup stability | Fixed identified startup lockups | Continue ordinary daily-use observation |
| Power characterization | Unplugged automatic suspend measured for 945.8 seconds without a suspend failure | Representative energy measurements with two unplugged endpoints |

These results use the owner's handset on kernel diagnostics 305 and 306, which
retain stock voltage settings. The sensor service is the native Linux service.
No camera frames or audio recordings were collected for these checks.

## Battery and charger

The BQ28Z610 reports the two-cell series pack. Sampled voltage was around
8.2–8.5 V. Charge is reported in µAh and current in µA. The pack voltage
already includes both cells, so charge values must not be doubled when
estimating energy. Positive pack current indicates charging and negative
current indicates net discharge. An attached USB source can supply some
power while the pack still discharges.

On this handset the gauge reported 2,150 mAh design capacity and 1,054 mAh
learned capacity, a ratio of 49.0%. These are gauge estimates. They do not
independently establish the battery's remaining capacity or prove that a
particular amount of degradation has occurred. The gauge's health flag was
Good throughout the recorded checks.

The PC supplied a 500 mA input limit. The tests preserved the input,
constant-charge and termination-current settings. They did not request a
higher voltage or override the charger's existing safety policy.

The reversible pause check on build 305 measured the following events.

| Request | Both sysfs states updated | Charger event | Gauge event |
| --- | --- | --- | --- |
| Pause charging | 5.75 ms | 11.08 ms | 545.82 ms |
| Resume automatic charging | 4.19 ms | 10.44 ms | 531.13 ms |

No mismatched charger/gauge status pair was observed during either check.
Automatic charging was restored and read back afterward. These are controlled
charge-pause measurements. They supplement the owner's earlier confirmation
that physical plug/unplug indication was fixed.

The first attempt ended after its pause measurement when the host timeout
expired. Automatic charging was confirmed restored. The final helper bounds
its netlink queue drain, and the repeat completed under a short sleep
inhibitor. The successful repeat supplies both results above.

## Thermal control

All 18 thermal zones returned plausible readings. Ten zones have passive
cooling bindings, consisting of the eight CPU sensors and two GPU sensors.
Every one activated its cooling device after temporarily lowering its
passive threshold. Each returned to cooling state zero after restoration.
The normal passive thresholds are 80 °C. All 17 SoC critical thresholds
remained at 105 °C during the test.

This checks the sensor-to-governor-to-cooling path without heating the phone
to its normal passive or critical thresholds. It does not measure sustained
thermal performance or exercise emergency shutdown. The test leaves charger
limits, voltage offsets and critical trips unchanged.

## Compass calibration

The AKM09918 produces changing magnetic field readings through NanoHub.
Its IIO scale is 0.0001 gauss per count. Steinerd's shared hard-iron
calibrator expects microtesla, so the IIO backend converts gauss to
microtesla before fitting.

The previous IIO path calculated a heading directly from the offset field
and reported a fixed low accuracy. The updated path fits and removes the
magnetic offset before rotating into screen coordinates. It publishes an
unknown heading until calibration is available. Read failures also clear a
previous heading instead of retaining it.

A continuous movement test produced a fitted field of 42.4 µT with software
confidence 3. The bias was saved privately in Steinerd's state directory.
After replacing the package and restarting only Steinerd, the saved bias
restored a heading around 149 degrees with low confidence 1. Confidence 1
on restart is intentional until fresh movement can validate the fit again.
The confidence values describe the fit and are not an angular error bound.

The fitted bias is specific to this handset and remains outside Git.
No fixed magnetic offset was added to the kernel or device profile.
The package installed for these checks is
steinerd-2027.01.02.r31-4-aarch64.pkg.tar.zst.
The calibration also restored after the kernel 306 reboot, producing changing
headings with provisional confidence 1.

The fit needs continuous changes in orientation. Holding just a few poses
may leave too few distinct readings. A slow roll through all directions,
with figure-eights away from magnets and steel, supplied enough data on this
handset. Reference north, tilt accuracy and behavior near accessories still
need separate checks.

## Ambient light and colour data

The TCS3701 raw value ranged from 30 to 269 during the movement and
cover/uncover check. The native sensor service also delivered changing
values. These are uncalibrated counts. A raw value of 220 must not be
interpreted as a verified measurement of 220 lux.

NanoHub delivers four RGBW words. The kernel originally kept three words
and published only the first through in_illuminance_raw. The additional
colour interfaces preserve all four words and share the same short sample
cache. The legacy first-word interface remains available.

| IIO attribute | Firmware word |
| --- | --- |
| in_intensity0_raw | 0 |
| in_intensity1_raw | 1 |
| in_intensity2_raw | 2 |
| in_intensity3_raw | 3 |

The channels use firmware indices until the physical colour mapping is verified.
Their labels include the sensor name and RGBW word index.
Diagnostic 306 completed 80 sets of reads through the new attributes. The
first word ranged from 183 to 200, word one stayed at 25, word two ranged
from 23 to 24 and word three stayed at zero in the sampled scene. These
results establish access to the four report words. They do not establish
four changing colour measurements. The legacy first-word readings agreed
with the corresponding intensity readings throughout that test.

The register protocol, sample freshness and channel selection have host test
coverage. Correct lux conversion still needs the panel/sensor calibration
and display-light compensation. The board's Android source includes an
ALS ratio, but that alone does not define the full RGBW-to-lux algorithm.
No arbitrary lux coefficient has been installed.

Read-only inspection of the owner's saved vendor image and the stock ODM
sensor library identifies another conversion boundary. In libhfmanager.so,
the RGBW event conversion divides the first three firmware words by the
reported sensor gain and obtains the fourth Android component from display
brightness history. That Android component is separate from firmware word
three. librgbwlightsensor.so provides sensor callbacks rather than a lux
formula. The board's sensor_config.json enables Wise Light factory
calibration but supplies no nonzero RGBW maximum values or conversion
coefficients. These interfaces alone do not establish calibrated lux.
Only the required libraries and configuration were copied. The temporary
read-only ODM mount, loop device and RAM-backed partition copy were removed.
No stock binary was installed as a Linux sensor service.

The kernel change is ba872889a. The actual decoder and read callback pass
51,923 fixture assertions, both normally and under address and undefined
behavior sanitizers. The fixture reproduces loss of word three on the
preceding source. A W=1 component build and strict patch check pass.

## Power characterization

Power characterization measures energy use under recorded conditions. It is
separate from establishing that frequency scaling, cooling and sleep work.
A useful standby test records input removal, AOD state, elapsed time,
suspended time, battery temperature and charge-counter change. USB charging
prevents a battery-drain comparison with an unplugged phone.

The read-only logger adds no wake alarms and holds no sleep inhibitor.
Its ordinary timer does not request a wake from suspend-to-idle. It records
both CLOCK_BOOTTIME and monotonic time, so time spent suspended is retained.
The gauge counter is coarse. Short intervals and small changes cannot
establish a precise battery-life figure.

### Unplugged observation on diagnostic 305

The January 2, 2027 run recorded 12 samples across 1,276.8 seconds, with
945.8 seconds spent suspended. The suspend-success counter increased by
one and the failure counter stayed at zero. All sampled battery, charger
and thermal validation checks passed. Battery temperature ranged from
34.6 to 36.4 °C. The ambient-display parameter was enabled before and
after the run.

Only one sample was taken with charger input absent. The next sample came
after USB reconnection, because the ordinary sampling timer did not wake
the phone. The charge counter fell by 13 mAh between those two samples,
but the endpoint includes charging after reconnection. It cannot supply
a reliable standby power or battery-life estimate. The summarizer
deliberately omits a power estimate for this mixed-input log. It records
the observed input-change brackets without assigning an exact insertion
or removal time.

The logger was stopped and its output copied before flashing diagnostic
306. No wake alarms, sleep inhibitors or suspend requests were added
during the unplugged observation. A future energy comparison needs an
unplugged endpoint taken before reconnecting the charger.

## Reproduce the checks

The following tools live in this documentation repository.

| Tool | Operation |
| --- | --- |
| [check-battery-thermal.py](reno5pro/check-battery-thermal.py) | Read-only snapshots and bounded interval logging. Validates the enabled board policy. |
| [check-cooling.py](reno5pro/check-cooling.py) | Requires --exercise. Briefly lowers each passive threshold and restores it, including on handled interruptions. |
| [check-charge-events.py](reno5pro/check-charge-events.py) | Requires --exercise. Briefly pauses charging, measures status events and restores automatic charging. |
| [test-battery-thermal.py](reno5pro/test-battery-thermal.py) | 22 host fixtures for units, measurement exclusions, elapsed clocks, event parsing and trip restoration. |
| [test-nanohub.py](reno5pro/test-nanohub.py) | Compiles the actual kernel sample decoder and IIO read callback against simulated events. |
| [check-nanohub.py](reno5pro/check-nanohub.py) | Read 80 live RGBW sets and check that legacy light, inertial and magnetic interfaces remain available. |

Run host tests from the project root.

    python3 -IB docs-mt6889/reno5pro/test-battery-thermal.py
    python3 -IB docs-mt6889/reno5pro/test-nanohub.py
    python3 -IB docs-mt6889/reno5pro/test-nanohub.py --sanitize

Copy phone tools into /run/power-sensors for a diagnostic session. For
example, the read-only logger can run for two minutes without changing policy.

    python3 -IB /run/power-sensors/check-battery-thermal.py --seconds 120 --interval 5

Summarize a collected JSON-lines log on the host without contacting the phone.

    python3 -IB docs-mt6889/reno5pro/check-battery-thermal.py --summarize battery-window.jsonl

The log also records the selected sleep mode and ambient-display parameter
when those interfaces are present. Input-change brackets cover the time
between observations and may include an entire suspend interval.

Save work before the optional cooling or charging-pause checks. They restore
settings on ordinary completion and handled signals. A forced kill can prevent
userspace cleanup, so reboot to restore board defaults after an interrupted
test whose restoration cannot be verified. Do not run the two write tests
concurrently with another power-policy test.
